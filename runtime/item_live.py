# -*- coding: utf-8 -*-
"""item_live.py —— 场外驻场道具（通灵兽 / 秘卷 / 陷阱 / 召唤物）的框读取

════════════════════════════════════════════════════════════════════════
为什么需要这个
════════════════════════════════════════════════════════════════════════
`addr_live` 只定位双方 **KHPlayerActor**，但训练场/对局里场上还有大量
**KHItemActor**：通灵兽（蛤蟆/蛞蝓/猿魔）、秘卷忍具、陷阱、分身、召唤物。
它们同样有判定框，能打到人，也必须画在 HUD 上。

════════════════════════════════════════════════════════════════════════
定位链（2026-11-13 实测）
════════════════════════════════════════════════════════════════════════
    actor(任意) + 0x2a0  m_moveCom
      → + 0xb0            KHBattleScene
        → + 0xd8          m_itemMgr   KHItemManager
          → + 0x40        m_itemDict  Dictionary<int, KHItemActor>
                          （+0x18 entries / +0x20 count，每 entry 24 字节：
                            +0 hash  +8 key(int)  +16 value(ptr)）

`KHItemActor : KHActor`，所以 `+0x50 transform / +0x298 motionCom /
+0x78 m_logicResId / +0x80 m_resID` 与玩家 actor 完全同构 ——
`addr_live.motion_of()` 和 `box_live.at()` 直接复用。

════════════════════════════════════════════════════════════════════════
道具分类（按 m_logicResId 前缀 + clip 名）
════════════════════════════════════════════════════════════════════════
    93401_*   通灵兽动作 clip（实测 93401_1 / 93401_2 最常见）
    clip=NULL 已消亡但对象未回收 —— 必须过滤，否则会画一堆鬼影

════════════════════════════════════════════════════════════════════════
输出（models/live_items.json）
════════════════════════════════════════════════════════════════════════
    {"t":..., "pid":..., "ok":true, "n":25,
     "items":[{"actor":..,"resID":"93401","clip":"93401_1","frame":3,
               "key":0,"dir":-1,"pos":[x,h,z],
               "atk":[[cx,ch,cz,sx,sh,sz]],"hurt":[[...]],
               "owner":"self|opp|unknown"}, ...]}
"""
from __future__ import annotations

import argparse
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A     # noqa: E402
import actor_live as AL   # noqa: E402
import box_live as B      # noqa: E402

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "live_items.json")

# ── 偏移（dump.cs:744795 KHItemManager / 708130 KHActor）──────────────
SCENE_ITEMMGR = 0xd8      # KHBattleScene.m_itemMgr
IM_DICT = 0x40            # KHItemManager.m_itemDict
DICT_ENTRIES = 0x18
DICT_COUNT = 0x20
ENTRY_SIZE = 24
ENTRY_KEY = 8
ENTRY_VAL = 16

ITEM_LOGICRESID = 0x78    # KHActor.m_logicResId
ITEM_RESID = 0x80         # KHActor.m_resID

SC = float(1 << 32)




# ════════════════════════════════════════════════════════════════════
# 全量 actor 枚举（scene.m_actorGroups）
# ════════════════════════════════════════════════════════════════════
SCENE_GROUPS = 0x80       # KHBattleScene.m_actorGroups : List<List<KHActor>>




def _fast_block(p, addr, ln):
    """用 read_i32 批量读一块内存（比 dd 快 40 倍）。

    ★ 为什么不用 A.rd：dd 通道每次 fork 一个 toybox（40 ms），
      all_actors 一次要读 11 个组 × 2 次 = 22 次 → 880 ms，
      而且每 0.5 s 刷新一次，直接把帧率拖死（实测单次 read 2675 ms）。
      read_i32 一次能带 200 个地址，11 个组的指针数组一共才几十个 int32。
    """
    if not addr or addr < 0x1000 or ln <= 0:
        return b""
    n = (ln + 3) // 4
    out = []
    for i in range(0, n, 200):
        part = [addr + (i + k) * 4 for k in range(min(200, n - i))]
        v = A._fast_read_i32(p, part)
        if not v or len(v) != len(part):
            return b""
        out.extend(v)
    return struct.pack("<%dI" % n,
                       *[x & 0xFFFFFFFF for x in out])[:ln]




def fast_kname(p, obj):
    """类名（快通道版）。`addr_live.kname` 走 dd（每次 40~280 ms），
    在道具枚举里调 20+ 次会把帧率拖死（profile 实测 6.1 s / 3 次）。

    结构：obj+0x00 klass → klass+0x10 char* name
    """
    if not obj or obj < 0x1000:
        return None
    k = A._fq64(p, obj)
    if not k or k < 0x1000:
        return None
    a = A._fq64(p, k + 0x10)
    if not a or a < 0x1000:
        return None
    b = _fast_block(p, a, 40)
    if not b:
        return None
    z = b.find(b"\0")
    if z <= 0:
        return None
    t = b[:z]
    return t.decode("ascii") if all(32 <= c < 127 for c in t) else None


def all_actors(p, scene, cap_group=64, cap_total=400):
    """枚举场景里**全部** KHActor（含飞行道具、分身、木龙、陷阱、通灵）。

    ══════════════════════════════════════════════════════════════════
    为什么改用 m_actorGroups 而不是 itemMgr.m_itemDict
    ══════════════════════════════════════════════════════════════════
    老板实测：放「解斑二技能木龙」后，木龙是**忍者技能创建的飞行道具**，
    它不进 `KHItemManager.m_itemDict`（那个字典只放系统道具：通灵/秘卷/陷阱），
    所以原实现完全看不到木龙。

    `scene + 0x80 m_actorGroups` 是 `List<List<KHActor>>` —— 场景维护的
    **全量 actor 分组**（按阵营/类型分组，每组一个 List）。实测 10 个组，
    合计 13 个 actor（11 个 KHItemActor + 2 个 KHPlayerActor），
    和 itemMgr 一致；木龙出现时它会多出来。

    ★ 结构（List<T>）：+0x10 _items（数组指针）/ +0x18 _size，
      元素从 items + 0x20 起，每个 8 字节指针。
    ══════════════════════════════════════════════════════════════════
    """
    if not scene or scene < 0x1000:
        return []
    g = A._fq64(p, scene + SCENE_GROUPS)
    if not g or g < 0x1000:
        return []
    # ★★★ 2026-11-13 修：原来用 `A.i32`（走 dd 通道，40 ms+）读 size，
    #   而且 +0x18 是 int64（高 32 位带版本号），读 int32 还会错位。
    #   改成一次批量读 items + size。
    _hv = A._fast_read_i32(p, [g + 0x10 + 4, g + 0x10, g + 0x18 + 4, g + 0x18])
    if not _hv or len(_hv) != 4:
        return []
    items = _u64(_hv[0], _hv[1])
    size = _u64(_hv[2], _hv[3]) & 0xFFFFFFFF
    if size >= 0x80000000:
        size -= 0x100000000
    if not items or not size or not (0 < size <= cap_group):
        return []
    buf = _fast_block(p, items + 0x20, size * 8)
    if not buf or len(buf) < size * 8:
        return []
    groups = [struct.unpack_from("<q", buf, i * 8)[0] for i in range(size)]

    # ★★★ 2026-11-13 优化：所有组的 (items, count) 一次批量读。
    #   原来逐组 `A._fq64` × 2 + `_fast_block` × 1 = 3 次 RPC/组，
    #   10 个组 = 30 次 RPC（实测 140~190 ms）。合并成 1 次读所有组的
    #   +0x10/+0x18，再对非空组批量读指针数组 —— 总共 2 轮。
    gaddrs = []
    for gp in groups:
        if gp > 0x1000:
            gaddrs += [gp + 0x10 + 4, gp + 0x10, gp + 0x18 + 4, gp + 0x18]
    if not gaddrs:
        return []
    gv = A._fast_read_i32(p, gaddrs)
    if not gv or len(gv) != len(gaddrs):
        return []

    inner = []      # [(li, n)]
    for j in range(0, len(gaddrs), 4):
        li = _u64(gv[j], gv[j + 1])
        n64 = _u64(gv[j + 2], gv[j + 3])
        n = n64 & 0xFFFFFFFF
        if n >= 0x80000000:
            n -= 0x100000000
        if li and li > 0x1000 and 0 < n <= cap_group:
            inner.append((li, n))
    if not inner:
        return []

    # 一次性读所有组的元素指针（按 200 个 int32 一块，_fast_block 已分块）
    out = []
    for li, n in inner:
        b2 = _fast_block(p, li + 0x20, n * 8)
        if not b2 or len(b2) < n * 8:
            continue
        for i in range(n):
            v = struct.unpack_from("<q", b2, i * 8)[0]
            if v > 0x1000:
                out.append(v)
                if len(out) >= cap_total:
                    return out
    return out


# ════════════════════════════════════════════════════════════════════
# 字典枚举
# ════════════════════════════════════════════════════════════════════
def dict_items(p, d, cap=256):
    """Dictionary<int, KHItemActor> → [(key, ptr)]。

    ★ 整块读 entries 再本地解析：逐 entry 用 dd 读会慢到不可用
      （一个 entry 3 次 adb 往返 × 40 ms）。
    """
    if not d or d < 0x1000:
        return []
    # ★★★ 2026-11-15：nowait + 快通道。`A.i32` 走 dd（单次 40~480 ms），
    #   道具枚举在采样热路径上，绝不能碰 dd。
    ent = A._fq64(p, d + DICT_ENTRIES, nowait=True)
    _cv = A._fast_read_i32(p, [d + DICT_COUNT])
    cnt = _cv[0] if _cv else None
    if not ent or not cnt or not (0 < cnt < cap):
        return []
    need = 0x20 + cnt * ENTRY_SIZE
    buf = _fast_block(p, ent, need)
    if not buf or len(buf) < 0x20 + ENTRY_SIZE:
        return []
    n = min(cnt, (len(buf) - 0x20) // ENTRY_SIZE)
    out = []
    for i in range(n):
        off = 0x20 + i * ENTRY_SIZE
        h = struct.unpack_from("<i", buf, off)[0]
        if h < 0:
            continue
        k = struct.unpack_from("<i", buf, off + ENTRY_KEY)[0]
        v = struct.unpack_from("<q", buf, off + ENTRY_VAL)[0]
        if v > 0x1000:
            out.append((k, v))
    return out




# ════════════════════════════════════════════════════════════════════
# 自动 carve 缺失的框表
# ════════════════════════════════════════════════════════════════════
_CARVING = set()      # 正在挖的 resID，避免重复
_CARVED = set()       # 已经试过的 resID（失败也不再重试，避免刷屏）
_CARVED_OK = set()    # 挖成功的 resID


def _auto_carve(p, rid, actor):
    """后台挖框表。**委托给 box_autocarve 统一队列**。

    ★ 2026-11-13（老板要求「必须适配所有角色，所有通灵/密卷」）：
      原来这里每个 rid 起一个线程，多道具同时出现时会并发 carve，
      把 nrtread 连接打满（实测 4 个道具并发 → 采样率掉到个位数）。
      现在统一进 box_autocarve 的**单 worker 队列**，顺序挖，永不并发。

    ★★★ 2026-11-15 修（老板：「有挂点但没粉框」）
    ══════════════════════════════════════════════════════════════════
    原来这里 **`except Exception: pass` 把全部异常吞掉**。
    实测面板进程里 `_auto_carve` 一直没把任务送进队列
    （诊断显示 `queue:0 pending:[] done:[]`，框表始终没生成），
    而终端**一个字都没有** —— 因为异常被这里吃掉了。
    改成：失败时打一行（全进程只打前 3 次，避免刷屏）。
    ══════════════════════════════════════════════════════════════════
    """
    try:
        import box_autocarve as AC
        AC.ensure(p, actor, rid)
        return
    except Exception as e:
        _ACERR["n"] += 1
        if _ACERR["n"] <= 3:
            print("[item] 挖表入队失败（第 %d 次，%s）：%s"
                  % (_ACERR["n"], rid, str(e)[:120]),
                  file=sys.stderr, flush=True)
        return


_ACERR = {"n": 0}


# ════════════════════════════════════════════════════════════════════
# 批量读取（144 Hz 用）
# ════════════════════════════════════════════════════════════════════
_DIC = {"t": 0.0, "pairs": [], "pid": None, "scene": 0}
_DBG = {"n": 0}
# ★★★ 2026-11-15（老板：「帧率不稳定，需求稳定在 140」）
#   `[item-dbg]` 原来**无条件**每 200 拍往 stderr 打一行（`flush=True`）。
#   道具线程 133 Hz ⇒ 每 1.5 s 写一次；但 stderr 是**同步且带锁**的，
#   一旦终端（PyCharm 控制台 / 被重定向的文件）缓冲慢，写操作就把
#   采样线程挂在那里，画面表现为「每隔一两秒卡一下」。
#   改成环境变量开关，默认**完全静默**；排障时 `HUD_ITEMDBG=1` 打开。
_DBG_ON = bool(os.environ.get("HUD_ITEMDBG"))
_PROBE_T = {"t": 0.0}   # collider 诊断节流
_P = {}     # 阶段计时
_NAME = {}     # actor -> (clipData_ptr, clip_name)  clip 名按 clipData 指针缓存
_RID = {}      # actor -> (resid_ptr, resID)          resID 极少变，同样缓存
_DICT_TTL = 0.5          # 字典结构刷新间隔（秒）；道具增减不频繁
_CLIP_TTL = 0.08         # clip 名解析间隔（秒）—— 道具动作切换比玩家慢，
                         # 0.08 s（约 12 Hz）足够，省下大量字符串解析
_LAST = {"t": 0.0, "out": []}




def _safe_read(p, addrs, chunk=64):
    """容错批量读：分块读，任何一块失败只丢那一块，不影响整体。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-13 修（老板报的「运行一段时间后道具全部消失」）
    ══════════════════════════════════════════════════════════════════
    原实现是「一次性读全部地址，`len(v) != len(a)` 就 `return []`」。
    只要**任意一个**道具的 actor 地址在读取瞬间被 GC 回收（地址无效），
    整批返回长度就会不匹配 —— 于是**全部道具一起消失**，而且每拍都失败，
    看起来就是「道具永久不显示了」。

    改成按 64 个地址分块：坏块返回 None，其余块正常返回，
    调用方按块拼装，单个道具失效只丢它自己。
    ══════════════════════════════════════════════════════════════════
    """
    if not addrs:
        return []
    out = []
    for i in range(0, len(addrs), chunk):
        part = addrs[i:i + chunk]
        v = A._fast_read_i32(p, part)
        if v and len(v) == len(part):
            out.extend(v)
        else:
            out.extend([0] * len(part))     # 坏块用 0 填充（后续校验会过滤）
    return out


def _u64(hi, lo):
    u = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
    return u - (1 << 64) if u >= (1 << 63) else u


# ★ 施法者 dir 缓存：{side: (actor, dir, t)}，2 s TTL。
#   走快通道后单次只需 ~1 ms，但仍没必要每拍都读（同一局 actor 不变）。
_ODIRC = {}


def batch_read(p, st, cc, s_pos=None, o_pos=None, ttl=_DICT_TTL):
    """一次读全部道具，RPC 次数与道具数量无关（4 轮批量）。

    ══════════════════════════════════════════════════════════════════
    为什么必须批量（2026-11-13 实测）
    ══════════════════════════════════════════════════════════════════
    逐道具 `probe()`：18 个道具 × 每个 4 次 RPC = 72 次 RPC ≈ 300 ms/拍。
    144 Hz 只有 6.94 ms 预算，差 40 倍。

    批量方案（4 轮，与道具数无关）：
        轮1  每个 actor 的 {tf, mc, resid_ptr}      → 1 次 RPC
        轮2  每个 mc 的 timeline                     → 1 次 RPC
        轮3  每个 timeline 的 {clip_ptr, total, frame} +
             每个 tf 的 {x, h, z, dir}               → 1 次 RPC
        轮4  每个 clip_ptr 的 name 指针              → 1 次 RPC
     另外：
        · 字典结构（actor 指针列表）缓存 0.4 s —— 道具增减不频繁
        · clip 名按 clipData 指针缓存 —— 同一动作内不变，跳过字符串解析
    ══════════════════════════════════════════════════════════════════
    """
    _P["t0"] = time.time()
    now = time.time()
    if (_DIC["pid"] != p or now - _DIC["t"] > ttl):
        scene = 0
        # ★★★ 2026-11-13 修（老板报的「木龙不出粉框」）
        #   原来只用调用方传进来的 `st` 走 scene 链。但 HUD 的 `st` 是
        #   启动时的对象，换对手/换场景后会过期 —— 它的 actor 指针失效，
        #   `mv = _fq64(a+0x2a0)` 读到 0，scene 拿不到，于是 `all_actors`
        #   返回空，`pairs` 为空 → **道具全部消失**。
        #   修法：依次尝试 ① 调用方 st  ② 磁盘缓存里的 scene（最新）
        #   ③ 磁盘缓存里的 actor。
        for side in ("self", "opp"):
            a = (st.get(side) or {}).get("actor")
            if not a:
                continue
            mv = A._fq64(p, a + A.ACTOR_MOVE)
            if mv and mv > 0x1000:
                sc = A._fq64(p, mv + A.MOVE_SCENE)
                if sc and sc > 0x1000:
                    scene = sc
                    break
        if not scene:
            c2 = A._load()
            if c2.get("pid") == p:
                scene = c2.get("scene") or 0
        if not scene:
            c2 = A._load()
            for side in ("self", "opp"):
                a = (c2.get(side) or {}).get("actor")
                if not a:
                    continue
                mv = A._fq64(p, a + A.ACTOR_MOVE)
                if mv and mv > 0x1000:
                    sc = A._fq64(p, mv + A.MOVE_SCENE)
                    if sc and sc > 0x1000:
                        scene = sc
                        break
                if scene:
                    break
        # ★ 数据源改成 `m_actorGroups`（全量 actor），不再只读 itemMgr：
        #   itemMgr 只有系统道具（通灵/秘卷/陷阱），看不到忍者技能创建的
        #   飞行道具（木龙、螺旋丸、影分身等）。老板实测木龙不显示就是这个原因。
        acts = all_actors(p, scene) if scene else []
        # 排除双方玩家 actor（它们单独画，不归道具）
        # ★ 两道排除：
        #   ① 缓存里的 self/opp actor 指针
        #   ② 类名是 KHPlayerActor 的（换对手后缓存指针会失效，
        #      只靠 ① 会把本体当成道具，实测就是这样重复画了一份）
        players = set()
        for side in ("self", "opp"):
            a = (st.get(side) or {}).get("actor")
            if a:
                players.add(a)
        keep = []
        for i, a in enumerate(acts):
            if a in players:
                continue
            nm = fast_kname(p, a)
            if nm and nm.startswith("KHPlayer"):
                continue
            keep.append((i, a))
        pairs = keep
        _DIC.update({"t": now, "pairs": pairs, "pid": p, "scene": scene,
                     "n_all": len(acts)})
        # ★ 字典刷新时清理失效缓存：actor 地址会被 GC 复用，
        #   `_NAME`/`_RID` 若留着旧 actor 的映射，会让新道具读到空名字
        #   然后被 `if not name: continue` 全部丢掉 —— 表现就是「道具突然消失」。
        live = set(v for _k, v in pairs)
        for k in list(_NAME):
            if k not in live:
                _NAME.pop(k, None)
        for k in list(_RID):
            if k not in live:
                _RID.pop(k, None)

    pairs = _DIC["pairs"]
    _DBG["n"] += 1
    if not pairs:
        if _DBG_ON and _DBG["n"] % 500 == 1:
            print("[item-dbg] pairs 为空 scene=%s pid=%s"
                  % (hex(_DIC.get("scene") or 0), _DIC.get("pid")),
                  file=sys.stderr, flush=True)
        return []

    _P["dic"] = time.time()
    acts = [v for _k, v in pairs]

    # ---- 轮1：tf / mc / resid_ptr（每个 6 个 int32）
    a1 = []
    for v in acts:
        a1 += [v + A.ACTOR_TF + 4, v + A.ACTOR_TF,
               v + A.ACTOR_MOTION + 4, v + A.ACTOR_MOTION,
               v + ITEM_RESID + 4, v + ITEM_RESID]
    v1 = _safe_read(p, a1)
    if not v1 or len(v1) != len(a1):
        return []
    tfs, mcs, rids = [], [], []
    for i in range(len(acts)):
        tfs.append(_u64(v1[i * 6], v1[i * 6 + 1]))
        mcs.append(_u64(v1[i * 6 + 2], v1[i * 6 + 3]))
        rids.append(_u64(v1[i * 6 + 4], v1[i * 6 + 5]))

    _P["r1"] = time.time()
    # ---- 轮2：mc → timeline
    a2 = []
    for mc in mcs:
        if mc and mc > 0x1000:
            a2 += [mc + A.MOTION_TIMELINE + 4, mc + A.MOTION_TIMELINE]
        else:
            a2 += [0, 0]
    good2 = [i for i in range(len(acts)) if mcs[i] and mcs[i] > 0x1000]
    tls = [0] * len(acts)
    if good2:
        addrs2 = []
        for i in good2:
            addrs2 += [mcs[i] + A.MOTION_TIMELINE + 4, mcs[i] + A.MOTION_TIMELINE]
        v2 = _safe_read(p, addrs2)
        if v2 and len(v2) == len(addrs2):
            for j, i in enumerate(good2):
                tls[i] = _u64(v2[j * 2], v2[j * 2 + 1])

    _P["r2"] = time.time()
    # ---- 轮3：tl → {clip_ptr, total, frame} + tf → {x,h,z,dir}
    good3 = [i for i in range(len(acts)) if tls[i] and tls[i] > 0x1000 and tfs[i]]
    a3, plan3 = [], []
    for i in good3:
        tl, tf = tls[i], tfs[i]
        plan3.append((i, len(a3)))
        a3 += [tl + A.TL_CLIP + 4, tl + A.TL_CLIP,
               tl + A.TL_TOTAL, tl + A.TL_FRAME]
        for k in range(3):
            a3 += [tf + A.TF_POS + k * 16 + 4, tf + A.TF_POS + k * 16]
        a3.append(tf + A.TF_DIR)
    v3 = _safe_read(p, a3) if a3 else []
    if not v3 or len(v3) != len(a3):
        return []
    # ★★★ 2026-11-13 修（老板：「木龙压根没往前放」）
    # ══════════════════════════════════════════════════════════════════
    # 实测：同一个木龙技能的 4 个 actor，**各自的 m_direction 竟然不一致**
    #   90421211 dir=-1   90421212 dir=-1   90421213 dir=+1   90421214 dir=+1
    # 而且同一 actor 在两次读取之间还会变（+1 ↔ -1）。
    # ⇒ 道具自己的 dir **不可靠**，不能用来做左右镜像。
    #
    # 道具的朝向应该继承**施法者**。实测（opp 在 -0.196、self 在 +4.184，
    # self 在 opp 的 +x 侧，opp dir=-1）：
    #   90421211 局部 x∈[-6.25,+0.25]
    #     用道具 dir(+1) → 世界 x∈[-6.45,+0.05]   背向 self ✗
    #     用施法者 dir(-1) → 世界 x∈[-0.45,+6.05]  覆盖 self ✓
    # ══════════════════════════════════════════════════════════════════
    # ★ 归属判断需要双方位置；调用方没传就先读一次（后面 688 行有同样兜底）
    if s_pos is None or o_pos is None:
        try:
            _one = AL.read(st, p)
            s_pos = s_pos or (_one.get("self") or {}).get("pos")
            o_pos = o_pos or (_one.get("opp") or {}).get("pos")
        except Exception:
            pass

    # ★★★ 2026-11-14 修（老板：「粉框的绘制还是慢一拍」）
    # ══════════════════════════════════════════════════════════════════
    # 原实现用 `A.i32()` 读施法者 dir —— 那是 **dd 通道，单次 40 ms+**：
    #     for side in ("self","opp"):  A.i32(...)
    #   两侧各一次 = 80 ms+/拍，直接把道具刷新压到 12 Hz。
    #   实测日志 `bg(n=)` 每秒只涨 12~13，就是这条命令的锅。
    #
    # 改法：① 走 `_fq64` + `_fast_read_i32` 快通道（0.5~2.4 ms）
    #       ② 两侧合并成**一次**批量读，不再串行
    #       ③ 结果按 actor 指针缓存 —— 同一局的施法者 actor 不变，
    #          只有换人/换场景才失效，正常对局里几乎零成本
    # ══════════════════════════════════════════════════════════════════
    _owner_dir = {}
    try:
        _dneed = []
        for _side in ("self", "opp"):
            _a = (st.get(_side) or {}).get("actor")
            if not _a:
                continue
            _ck = _ODIRC.get(_side)
            if _ck and _ck[0] == _a and (now - _ck[2]) < 0.35:
                _owner_dir[_side] = _ck[1]
                continue
            _tf = A._fq64(p, _a + A.ACTOR_TF)
            if _tf and _tf > 0x1000:
                _dneed.append((_side, _a, _tf))
        if _dneed:
            _dv = _safe_read(p, [_t + A.TF_DIR for (_sd, _aa, _t) in _dneed])
            if _dv and len(_dv) == len(_dneed):
                for _j, (_sd, _aa, _t) in enumerate(_dneed):
                    _owner_dir[_sd] = _dv[_j]
                    _ODIRC[_sd] = (_aa, _dv[_j], now)
    except Exception:
        pass

    stage = {}
    _drop = {"range": 0, "pos": 0, "noname": 0, "noframes": 0}
    for i, o in plan3:
        cd = _u64(v3[o], v3[o + 1])
        total, frame = v3[o + 2], v3[o + 3]
        pos = tuple(v3[o + 4 + 2 * k] + (v3[o + 5 + 2 * k] & 0xFFFFFFFF)
                    / 4294967296.0 for k in range(3))
        dirv = v3[o + 10]
        if not (1 <= total <= 400 and 0 <= frame <= total + 8):
            _drop["range"] += 1
            continue
        if abs(pos[0]) > 60:
            _drop["pos"] += 1
            continue
        stage[i] = {"cd": cd, "total": total, "frame": frame,
                    "pos": pos, "dir": dirv, "own_dir": dirv}

    _P["r3"] = time.time()
    # ---- 轮4：clip 名（按 clipData 指针缓存）
    #    ★ 节流：clip 名解析要读 il2cpp String（每个 ~1 ms），
    #      11 个道具就是 11 ms。道具动作切换远慢于玩家，0.08 s 刷一次足够。
    need = [i for i in stage if stage[i]["cd"] and stage[i]["cd"] > 0x1000]
    if need:
        a4 = []
        for i in need:
            a4 += [stage[i]["cd"] + A.CLIP_NAME + 4, stage[i]["cd"] + A.CLIP_NAME]
        v4 = _safe_read(p, a4)
        if v4 and len(v4) == len(a4):
            for j, i in enumerate(need):
                stage[i]["name_ptr"] = _u64(v4[j * 2], v4[j * 2 + 1])

    _P["r4"] = time.time()
    out = []
    for i, d in stage.items():
        actor = acts[i]
        name = None
        nptr = d.get("name_ptr")
        if nptr:
            c = _NAME.get(actor)
            if c and c[0] == nptr:
                name = c[1]
            else:
                name = A._fstr(p, nptr)
                if name:
                    _NAME[actor] = (nptr, name)
        if not name:
            _drop["noname"] += 1
            continue
        rid = None
        if rids[i] and rids[i] > 0x1000:
            c = _RID.get(actor)
            if c and c[0] == rids[i]:
                rid = c[1]
            else:
                rid = A._fstr(p, rids[i])
                if rid:
                    _RID[actor] = (rids[i], rid)
        # ★★★ 2026-11-13：道具的 dir 不可靠（同技能多 actor 各不相同、
        #   且会来回跳），左右镜像改用**施法者**的 dir。
        #   归属按 pos.x 离谁近判断（道具 transform 位置基本等于施法者或
        #   其前方几米处，用距离足以区分）。
        _own = "opp"
        _why_dir = "默认"
        try:
            _sxp = (s_pos or (None,))[0]
            _oxp = (o_pos or (None,))[0]
            if _sxp is not None and _oxp is not None:
                _ds = abs(d["pos"][0] - _sxp)
                _do = abs(d["pos"][0] - _oxp)
                # ★★★ 2026-11-14 22:31 回退（老板：「错了，原来才是对的」）
                #   上一版加了 0.6 m 滞回 + 连续 3 拍确认，老板判定为错。
                #   回到原始判据：按 pos.x 离谁近直接归属。
                _own = ("opp" if _do <= _ds else "self")
                _why_dir = ("pos.x 距敌 %.2f / 距我 %.2f → 判 %s"
                            % (_do, _ds, _own))
            else:
                _why_dir = "缺双方坐标，退回默认 opp"
        except Exception as _e:
            _why_dir = "归属判定异常：%s" % str(_e)[:30]
        # ★★★ 2026-11-14 22:31 回退（老板：「错了，原来才是对的」）
        # ══════════════════════════════════════════════════════════════
        # 我上一版把朝向改成「几何判据」（按道具在施法者哪一侧推 dir），
        # 老板实测判定为**错**。这里完整回退到原来的口径：
        #     优先用**施法者**的 m_direction，缺失才退回道具自身 dir。
        # 这是 2026-11-13 用实测数据定下来的做法，老板认可的那一版。
        #   铁证（当时实测）：90421211 局部 x∈[-6.25,+0.25]
        #     用道具 dir(+1) → 世界 [-6.45,+0.05] 背向 self ✗
        #     用施法者 dir(-1) → 世界 [-0.45,+6.05] 覆盖 self ✓
        # 教训：**方向语义已在实测里钉死过，不要再用新推理去覆盖它。**
        # ══════════════════════════════════════════════════════════════
        _dir_use = _owner_dir.get(_own) or d["dir"]
        _dir_src = ("施法者(%s).dir" % _own) if _owner_dir.get(_own) else \
                   ("道具自身.dir(兜底)")

        rec = {"actor": actor, "tf": tfs[i], "resID": rid,
               "clip": name, "frame": d["frame"], "total": d["total"],
               "key": None, "event": None, "dir": _dir_use,
               "own_dir": d["dir"], "owner": _own,
               "dir_src": _dir_src, "why_dir": _why_dir,
               "pos": [round(v, 4) for v in d["pos"]],
               "atk": [], "hurt": [], "hit_frame": False}
        key_id = rid or (name.split("_")[0] if "_" in name else None)
        if key_id:
            # ★★★ 2026-11-13 修（老板报的「道具粉框不打印 / 不通用」）
            #   原来 `cc[key_id] = B.load(...)` 会把 None **缓存住** ——
            #   后台 `_auto_carve` 挖出框表后，`cc` 里还是 None，
            #   永远不再重试 → 该道具永久没有框（实测 HUD 里 items=1 atkboxes=0，
            #   独立进程同样数据有框，因为独立进程的 cc 是全新的）。
            #   修法：None 不缓存，每拍重试 `B.load`（命中 `_CACHE` 时 0 成本）。
            clips = cc.get(key_id)
            if clips is None:
                clips = B.load(key_id)
                if clips is not None:
                    cc[key_id] = clips
                else:
                    _auto_carve(p, key_id, actor)
            if clips:
                b = B.at(clips, name, d["frame"], d["pos"], _dir_use,
                         resid=key_id)
                rec["key"] = b.get("key")
                rec["event"] = b.get("event")
                rec["hit_frame"] = bool(b.get("hit_frame"))
                # ★ 合理性过滤（2026-11-13）：木龙这类道具的框可能异常巨大
                #   （实测通灵框 size.y = 9.40，覆盖整个场地高度）。
                #   超限的框直接丢掉，否则会糊满屏幕 + 拖慢 Tk 重绘
                #   （老板报的「粉框异常」）。
                def _ok(bb):
                    cx, cy, cz, sx, sy, sz = bb
                    if not (abs(cx) < 40 and abs(cy) < 20 and abs(cz) < 20):
                        return False
                    if sx > 60 or sy > 30 or sz > 30:
                        return False
                    return True
                rec["atk"] = [[round(v, 4) for v in x]
                              for x in (b.get("atk") or []) if _ok(x)]
                rec["hurt"] = [[round(v, 4) for v in x]
                               for x in (b.get("hurt") or []) if _ok(x)]

                # ★★★ 2026-11-13 最终版：**框表驱动**，collider 只作诊断
                # ══════════════════════════════════════════════════════════
                # 走过的弯路（老板逐次否决）：
                #   v1 用 collider 覆盖框表 → 木龙全程 collider-idle，
                #      **一个框都不显示**（collider 只在真正判定帧才写入）
                #   v2 把 collider 降级为诊断 → 框表每帧都给框，但方向错
                #
                # 现在的口径：
                #   · 绘制**以框表为准**（每帧都有值，是完整的判定带形态）
                #   · 左右镜像用**施法者的 dir**（道具自己的 dir 不可靠，
                #     同技能多 actor 各不相同且会来回跳，见上面 _owner_dir）
                #   · collider 只记录到 atk_probe，供排查
                # ══════════════════════════════════════════════════════════
                try:
                    import collider_live as CL
                    # ★ 诊断字段节流 0.5 s（每帧读 2.4 ms × N 个道具会拖垮帧率）
                    _now = time.time()
                    if _now - _PROBE_T.get("t", 0.0) >= 0.5:
                        _PROBE_T["t"] = _now
                        ca = CL.read_attack(p, actor)
                    else:
                        ca = None
                    if ca and ca.get("ok"):
                        w = []
                        for ab in ca.get("aabbs") or []:
                            c, sz = ab.get("center"), ab.get("size")
                            if c and sz and any(abs(v) > 1e-9 for v in sz):
                                w.append([round(v, 4) for v in
                                          (c[0], c[1], c[2],
                                           sz[0], sz[1], sz[2])])
                        if not w:
                            cand = ca.get("boxes") or []
                            if not cand and any(
                                    abs(v) > 1e-9 for v in ca.get("size") or ()):
                                cand = [(ca.get("pos"), ca.get("size"))]
                            for lp, ls in cand:
                                if lp and ls and any(abs(v) > 1e-9 for v in ls):
                                    tw = B.to_world(
                                        (lp[0], lp[1], lp[2],
                                         ls[0], ls[1], ls[2]),
                                        d["pos"], _dir_use)
                                    w.append([round(v, 4) for v in tw])
                        if w:
                            rec["atk_probe"] = [x for x in w if _ok(x)]
                except Exception:
                    pass
                rec["atk_src"] = "table"
        rec["resID"] = key_id
        out.append(rec)

    # ---- 归属（按位置离谁近）
    if s_pos is None or o_pos is None:
        _one = AL.read(st, p)
        s_pos = s_pos or (_one.get("self") or {}).get("pos")
        o_pos = o_pos or (_one.get("opp") or {}).get("pos")

    def near(pos, ref):
        if not pos or not ref:
            return 1e9
        dx = pos[0] - ref[0]
        dz = pos[2] - ref[2]       # 纵深直读，不投影（见 addr_live.read 的资产铁证）
        return (dx * dx + dz * dz) ** 0.5

    _P["end"] = time.time()
    _DBG["n"] += 1
    if _DBG_ON and (_DBG["n"] % 200 == 1 or _drop["noname"] or _drop["range"]):
        if _DBG["n"] % 200 == 1:
            print("[item-dbg] 全量=%s 非玩家=%d 通过=%d 丢: range=%d pos=%d noname=%d"
                  % (_DIC.get("n_all"), len(pairs), len(out),
                     _drop["range"], _drop["pos"], _drop["noname"]),
                  file=sys.stderr, flush=True)

    for it in out:
        ds, do = near(it["pos"], s_pos), near(it["pos"], o_pos)
        it["d_self"] = round(ds, 2)
        it["d_opp"] = round(do, 2)
        it["owner"] = "self" if ds < do else "opp"
    return out


# ════════════════════════════════════════════════════════════════════
# 快通道 motion（道具专用）
# ════════════════════════════════════════════════════════════════════
def fast_motion(p, mc):
    """只走 read_i32 批量，读 {clip, frame, total}。

    ★ 为什么不用 `addr_live.motion_of`：它内部用 `q64`/`rd`（dd 通道，
      每次 fork toybox ~40 ms）读 timeline、clipData、String，实测单次 789 ms。
      20 个道具 × 789 ms = 15.8 s/拍，144 Hz 根本不可能。

    本函数用 3 次 read_i32（各 ~2 ms）完成：
        mc + 0x38 → timeline
        timeline + 0x38/+0x3c → total/frame
        timeline + 0x20 → clipData ; clipData + 0x10 → name String
    """
    if not mc or mc < 0x1000:
        return None
    tl = A._fq64(p, mc + A.MOTION_TIMELINE)
    if not tl or tl < 0x1000:
        return None
    v = A._fast_read_i32(p, [tl + A.TL_TOTAL, tl + A.TL_FRAME])
    if not v or len(v) != 2:
        return None
    total, frame = v
    if not (1 <= total <= 400 and 0 <= frame <= total + 8):
        return None
    clip = None
    cd = A._fq64(p, tl + A.TL_CLIP)
    if cd and cd > 0x1000:
        clip = A._fstr(p, A._fq64(p, cd + A.CLIP_NAME) or 0)
    if not clip:
        clip = A._fstr(p, A._fq64(p, mc + A.MOTION_NAME) or 0)
    return {"clip": clip, "frame": frame, "total": total,
            "timeline": tl, "motion_com": mc}


# ════════════════════════════════════════════════════════════════════
# 单个道具
# ════════════════════════════════════════════════════════════════════
def probe(p, actor, cc=None):
    """读一个 KHItemActor 的完整状态；不是有效道具返回 None。

    ★ 性能（2026-11-13）：全部走 nrtread 快通道。
      原来用 A.f64 / A.i32 / A.rd（dd 通道，每次 fork 一个 toybox ~40 ms），
      20 个道具 × 8 次读 = 6.4 s，`item_live.py --once` 直接超时。
      现在用一次 read_i32 批量拿 actor 的 4 个指针 + transform 的 4 个字段。
    """
    if not actor or actor < 0x1000:
        return None

    # ---- 一次批量读：actor+0x50(tf) / actor+0x298(mc) / actor+0x78 / actor+0x80
    v = A._fast_read_i32(p, [actor + A.ACTOR_TF + 4, actor + A.ACTOR_TF,
                             actor + A.ACTOR_MOTION + 4, actor + A.ACTOR_MOTION,
                             actor + ITEM_LOGICRESID + 4, actor + ITEM_LOGICRESID,
                             actor + ITEM_RESID + 4, actor + ITEM_RESID])
    if not v or len(v) < 8:
        return None

    def _u64(hi, lo):
        u = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
        return u - (1 << 64) if u >= (1 << 63) else u

    tf = _u64(v[0], v[1])
    mc = _u64(v[2], v[3])
    logic_ptr = _u64(v[4], v[5])
    resid_ptr = _u64(v[6], v[7])
    if not tf or tf < 0x1000 or not mc or mc < 0x1000:
        return None

    # ---- 快通道版 motion（A.motion_of 走 dd 通道，单次 789 ms，不可用）
    m = fast_motion(p, mc)
    if not m:
        return None
    # ★ clip=NULL 表示对象已消亡但未回收 —— 必须过滤，否则画鬼影
    clip = m.get("clip")
    if not clip:
        return None

    # ---- transform 的三个坐标 + dir，一次批量
    addrs = []
    for k in range(3):
        addrs += [tf + A.TF_POS + k * 16 + 4, tf + A.TF_POS + k * 16]
    addrs.append(tf + A.TF_DIR)
    vv = A._fast_read_i32(p, addrs)
    if not vv or len(vv) != 7:
        return None
    pos = tuple(vv[2 * k] + (vv[2 * k + 1] & 0xFFFFFFFF) / 4294967296.0
                for k in range(3))
    if abs(pos[0]) > 60:
        return None
    dirv = vv[6]

    logic = A._fstr(p, logic_ptr)
    resid = A._fstr(p, resid_ptr)
    # 道具的 resID 常常是空，用 logicResId 的数值前缀兜底
    key_id = resid or (logic.split("_")[0] if logic and "_" in logic else logic)

    rec = {"actor": actor, "tf": tf, "resID": key_id, "logic": logic,
           "clip": clip, "frame": m.get("frame"), "total": m.get("total"),
           "key": None, "event": None, "dir": dirv,
           "pos": [round(v, 4) for v in pos],
           "atk": [], "hurt": [], "hit_frame": False, "owner": "unknown"}

    clips = None
    if key_id:
        cc = cc if cc is not None else {}
        if key_id not in cc:
            cc[key_id] = B.load(key_id)
        clips = cc[key_id]
    if clips:
        b = B.at(clips, clip, m.get("frame"), pos, dirv, resid=key_id)
        rec["key"] = b.get("key")
        rec["event"] = b.get("event")
        rec["hit_frame"] = bool(b.get("hit_frame"))
        rec["atk"] = [[round(v, 4) for v in x] for x in b.get("atk") or []]
        rec["hurt"] = [[round(v, 4) for v in x] for x in b.get("hurt") or []]
    return rec


# ════════════════════════════════════════════════════════════════════
# 全部道具
# ════════════════════════════════════════════════════════════════════
def read(st=None, p=None, cc=None, verbose=False, s_pos=None, o_pos=None):
    """枚举场上全部道具。

    ★ 用 `scene+0xd8` 而不是全内存扫：itemMgr 是唯一权威来源，
      包含通灵兽 / 秘卷 / 陷阱 / 分身，且自动排除已回收对象。

    参数 `s_pos` / `o_pos`：调用方（如 `hit_live`）已经读过双方坐标时传进来，
    避免这里重复调 `actor_live.read()`（多一次 10 ms + 多一轮 RPC）。
    """
    st = st or A.ensure(verbose=False)
    p = p or st.get("pid") or A.pid(fast=True)
    cc = cc if cc is not None else {}

    # 任意一个玩家 actor 都能走到 scene
    # ★ 全部走 _fq64 快通道（A.scene_of / A.q64 走 dd，单次 40 ms）
    scene = 0
    for side in ("self", "opp"):
        a = (st.get(side) or {}).get("actor")
        if not a:
            continue
        mv = A._fq64(p, a + A.ACTOR_MOVE)
        if mv and mv > 0x1000:
            sc = A._fq64(p, mv + A.MOVE_SCENE)
            if sc and sc > 0x1000:
                scene = sc
                break
    if not scene:
        return {"t": round(time.time(), 3), "pid": p, "ok": False,
                "why": "拿不到 KHBattleScene", "n": 0, "items": []}

    mgr = A._fq64(p, scene + SCENE_ITEMMGR)
    if not mgr or mgr < 0x1000:
        return {"t": round(time.time(), 3), "pid": p, "ok": False,
                "why": "m_itemMgr 为空", "scene": scene, "n": 0, "items": []}

    items = batch_read(p, st, cc, s_pos=s_pos, o_pos=o_pos)

    # 归属：按位置离谁近（道具本身没有阵营字段，这是唯一可靠判据）
    if verbose:
        print("[item] 全量 actor %s → 非玩家 %d → 有效道具 %d 个"
              % (_DIC.get("n_all"), len(_DIC["pairs"]), len(items)),
              flush=True)
        for it in items[:20]:
            print("   %-8s %-12s f=%-3s pos=(%+.2f,%+.2f,%+.2f) "
                  "atk=%d hurt=%d %s"
                  % (it["resID"], it["clip"], it["frame"],
                     it["pos"][0], it["pos"][1], it["pos"][2],
                     len(it["atk"]), len(it["hurt"]), it["owner"]), flush=True)

    return {"t": round(time.time(), 3), "pid": p, "ok": True,
            "scene": scene, "n_raw": len(_DIC["pairs"]),
            "n_all": _DIC.get("n_all"), "n": len(items),
            "items": items}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=30.0)
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--print", dest="pr", action="store_true")
    ap.add_argument("--watch", type=float, default=0.0,
                    help="持续采样 N 秒并统计道具变化")
    a = ap.parse_args()

    try:
        st = A.ensure(verbose=True)
    except A.NotInBattle as e:
        print("[item] 未进战斗：%s" % e)
        return 1

    cc = {}
    if a.watch > 0:
        t0 = time.time()
        seen = {}
        while time.time() - t0 < a.watch:
            r = read(st, cc=cc)
            for it in r["items"]:
                k = (it["resID"], it["clip"])
                seen[k] = seen.get(k, 0) + 1
            print("[%5.1fs] %d 个道具" % (time.time() - t0, r["n"]), flush=True)
            time.sleep(0.5)
        print("\n出现过的 (resID, clip)：")
        for k, v in sorted(seen.items(), key=lambda x: -x[1]):
            print("  %-10s %-14s %d 拍" % (k[0], k[1], v))
        return 0

    dt = 1.0 / max(1.0, a.hz)
    n = 0
    t0 = time.time()
    while True:
        r = read(st, cc=cc)
        n += 1
        r["hz"] = round(n / max(1e-6, time.time() - t0), 1)
        tmp = OUT + ".tmp"
        try:
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(r, f, ensure_ascii=False)
            os.replace(tmp, OUT)
        except Exception as e:
            print("[item] 写文件失败：%s" % e)
        if a.pr:
            print("[%5.1fHz] %d 个道具" % (r["hz"], r["n"]), flush=True)
        if a.once:
            break
        time.sleep(dt)
    return 0


if __name__ == "__main__":
    sys.exit(main() or 0)
