# -*- coding: utf-8 -*-
"""box_live_online.py —— 在线直读当前帧动画框（**不依赖任何磁盘框表**）

════════════════════════════════════════════════════════════════════════
它解决什么问题
════════════════════════════════════════════════════════════════════════
老板反复报「换忍者后没有受击框 / 没有伤害判定框」。

旧链路：`side_boxes` → `B.load(resID)` → 磁盘 `boxes_<resID>.json`
        → 表不存在 ⇒ 后台 `carve_actor` 挖全表 ⇒ **30~40 s 后才出框**
        ⇒ 换任何一个没挖过的忍者，面板在 30 秒里一片空白。

更糟的是 `carve_actor` 要跑上千次 RPC。它在后台线程里跑时：
  · 抢 nrtread 连接（设备侧 fork 并发，但带宽/锁仍有争用）
  · 每读一次 `time.sleep(0.5ms)` 限速
  ⇒ 实测 **33 s**（前台单线程跑只要 1.2 s）
  ⇒ 期间只要 actor 被换掉 / 场景重建，挖出来的表就是错的或空的
  ⇒ 日志实测 `99091_p 0 clip（第 1..14 次，下次重试）` 无限循环。

════════════════════════════════════════════════════════════════════════
在线直读：为什么不挖全表也能画框
════════════════════════════════════════════════════════════════════════
游戏内存里，**当前正在播放的那一帧**的 `AnimationBoxData` 本来就存在，
指针链是现成的：

    KHActorActor + ACTOR_MOTION(0x298) → MotionCom
    MotionCom    + MOTION_TIMELINE(0x38) → MotionTimeline
    MotionTimeline + TL_FRAME(0x3c)      → 当前帧号 int32
    MotionTimeline + TL_CLIP(0x20)       → **AnimationClipData（当前 clip！）**
    Clip         + CLIP_KF(0x30)         → Dictionary<int, AnimationFrame>
    Dict         + 0x18 / 0x20           → entries 数组 / count
    entry(24B)   + 0x10                  → AnimationFrame.value
    Frame        + FRAME_BOX(0x18)       → AnimationBoxData（0x200 字节）

⇒ 只要 **7~8 次 RPC** 就能拿到「此刻这一帧」的完整框，
   **完全不需要扫描 clip 名表（73 次），更不需要挖全部 73 个 clip。**

实测（pid 2869，self/opp 各自）：
    取链（mot/tl/clip/kf/entries/cnt）   3.6 ~ 14.1 ms
    读 entries + frame + box(0x200)      6.1 ~ 24.2 ms
    与磁盘表比对数值**完全一致**          hurt_size0=(0.71,1.34,0.25)

════════════════════════════════════════════════════════════════════════
性能：稳态 **零** 额外开销
════════════════════════════════════════════════════════════════════════
关键在**按指针缓存**：

    · AnimationClipData **是常驻对象**（actorData.clips 里活到换人），
      同一 clip 反复播放时 clipPtr 不变 ⇒ keyframes 字典不用重读
    · AnimationFrame / AnimationBoxData 同样是常驻对象
      ⇒ 同一 (clipPtr, framePtr) 的 box 解析结果永久复用

所以：

    换忍者第一拍：  clipPtr 变了 ⇒ 重读 keyframes（~10 ms，一次）
    后续每一拍：    只读 timeline 的 frame(4B) + clip(8B) ⇒ 命中缓存 ⇒ 0 RPC

⇒ **对采样率零影响**。面板仍是 110 Hz。
   （对比旧路径：换忍者后 30 s 内完全画不出框，且后台 carve 吃带宽拖慢采样。）

════════════════════════════════════════════════════════════════════════
与磁盘表的关系：**在线优先，磁盘补位**
════════════════════════════════════════════════════════════════════════
    · 在线直读成功  → 直接用（当前帧真值，绝无「表残缺」问题）
    · 在线直读失败  → 回退磁盘表（离线分析 / 设备不支持时仍可用）
    · 两者都无      → 后台低优先级 carve **兜底并落盘**（不再阻塞画框）

磁盘表从此只承担「离线工具」和「异常兜底」两个角色，
不再是画框的必经之路。
════════════════════════════════════════════════════════════════════════
"""
from __future__ import annotations

import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A  # noqa: E402

# ---- 偏移（与 carve_boxes.py 同源，全部来自 il2cpp/KiHan_dump.cs）
ACTOR_MOTION = A.ACTOR_MOTION          # 0x298
MOTION_TIMELINE = A.MOTION_TIMELINE    # 0x38
TL_CLIP = A.TL_CLIP                    # 0x20
TL_TOTAL = A.TL_TOTAL                  # 0x38
TL_FRAME = A.TL_FRAME                  # 0x3c

CLIP_KF = 0x30                         # AnimationClipData.keyframes
DICT_ENTRIES = 0x18                    # Dictionary.entries
DICT_COUNT = 0x20                      # Dictionary.count
ENTRY_BASE = 0x20                      # 元素从 +0x20 起
ENTRY_SIZE = 24                        # hash(4) next(4) key(4) pad(4) value(8)
E_HASH, E_KEY, E_VAL = 0, 8, 16

FRAME_INDEX = 0x10
FRAME_BOX = 0x18
BOX_LEN = 0x200
BOX_MASK = 0x1f8

BOX_FIELDS = (
    ("attack_pos", 0x10), ("attack_size", 0x40),
    ("weapon_pos", 0x70), ("weapon_size", 0xa0),
    ("hurt_pos0", 0xd0), ("hurt_size0", 0x100),
    ("hurt_pos1", 0x130), ("hurt_size1", 0x160),
    ("hurt_pos2", 0x190), ("hurt_size2", 0x1c0),
)

SC = float(1 << 32)

# ══════════════════════════════════════════════════════════════════════
# 缓存（全部按**指针**键，指针变了才重读 ⇒ 稳态 0 RPC）
# ══════════════════════════════════════════════════════════════════════
# clipPtr -> {"total":int,"items":[(key, framePtr), ...] 按 key 升序}
_KF = {}
# framePtr -> box dict 或 None（解析失败）
_BOX = {}
# (clipPtr, key) -> box dict   已按 key 定型的框（同一 key 连续命中几十拍）
_BYKEY = {}
# actorPtr -> {"pid":int, "clip":int}  用于判断「换人了」要不要清缓存
_OWN = {}

# 统计
_STAT = {"hit": 0, "miss": 0, "rpc": 0, "fail": 0, "last_ms": 0.0}

_MAXKF = 4096       # 单个 clip 最多缓存 4096 个关键帧
_MAXBOX = 8192      # 全局最多缓存 8192 个 frame box


def stat():
    return dict(_STAT)


def reset():
    """换场景/换 pid 时清空。"""
    _KF.clear()
    _BOX.clear()
    _BYKEY.clear()
    _OWN.clear()


# ---------------------------------------------------------------- 底层读
def _rd(p, addr, ln):
    """整块读 ln 字节（走快通道批量 read_i32，**不许走 dd**）。

    返回 bytes 或 None。ln 必须是 4 的倍数（本模块内部全部对齐）。
    """
    if not p or not addr or addr < 0x1000 or ln <= 0:
        return None
    n = (ln + 3) // 4
    A._STAT_RPC = getattr(A, "_STAT_RPC", 0) + 1
    _STAT["rpc"] += 1
    vals = A._fast_read_i32(p, [addr + i * 4 for i in range(n)])
    if not vals or len(vals) != n:
        return None
    return struct.pack("<%dI" % n, *[x & 0xFFFFFFFF for x in vals])


def _q32(buf, off):
    """FScalar = int64 raw + int64 flag，值 = raw / 2^32。"""
    if off + 16 > len(buf):
        return 0.0
    raw, flag = struct.unpack_from("<qQ", buf, off)
    return round(raw / SC, 6) if flag else 0.0


def _vec3(buf, off):
    return {"x": _q32(buf, off), "y": _q32(buf, off + 16), "z": _q32(buf, off + 32)}


# ---------------------------------------------------------------- 链条
def chain(p, actor, motion=None):
    """取「当前 clip + 帧号 + 关键帧表指针」。返回 dict 或 None。

    ★★★ 2026-11-15 性能（老板：「非常卡顿，帧率和采样率也低」）
    ══════════════════════════════════════════════════════════════════
    **优先复用 `actor_live.read()` 已经读到的 motion 数据**。
    `AL.read` 每拍本来就要读 timeline 的 total/frame/clip_ptr
    （实测 AL.read 一次 22 次 RPC、26 ms，是采样率掉到 64 Hz 的真凶）。

    本模块如果再去读一遍同样的字段 ⇒ **每侧每拍白加 2 次 RPC ≈ 2.4 ms**。
    改法：调用方把 `st[side]["motion"]` 传进来（`clip_ptr` 已含），
    这里直接复用 ⇒ **稳态 0 额外 RPC**。

    只有 motion 缺失（在线直读被单独调用、或 AL.read 失败）时才自己读。
    ══════════════════════════════════════════════════════════════════
    """
    if not actor or actor < 0x1000:
        return None

    # ---- 快路：复用 AL.read 的结果（零 RPC）
    if motion:
        clip = motion.get("clip_ptr") or 0
        total = motion.get("total")
        frame = motion.get("frame")
        if clip and clip > 0x1000 and total and frame is not None:
            kf = _kf_of(p, clip)
            return {"clip": clip, "total": total, "frame": frame, "kf": kf}

    # ---- 慢路：自己读（仅在 motion 不可用时）
    mc = A._fq64(p, actor + ACTOR_MOTION, nowait=True)
    if not mc or mc < 0x1000:
        return None
    tl = A._fq64(p, mc + MOTION_TIMELINE, nowait=True)
    if not tl or tl < 0x1000:
        return None
    # 一次批量：total(i32) + frame(i32) + clip 低32 + clip 高32
    #   clip = int64 @ tl+TL_CLIP（0x20）⇒ lo 在 +0x20，hi 在 +0x24
    v = A._fast_read_i32(p, [tl + TL_TOTAL, tl + TL_FRAME,
                             tl + TL_CLIP, tl + TL_CLIP + 4])
    _STAT["rpc"] += 1
    if not v or len(v) != 4:
        return None
    total, frame = v[0], v[1]
    clip = ((v[3] & 0xFFFFFFFF) << 32) | (v[2] & 0xFFFFFFFF)
    if not clip or clip < 0x1000:
        return None

    # ---- keyframes 缓存（抽成 _kf_of，慢路 / 快路共用）
    kf = _kf_of(p, clip)
    return {"clip": clip, "total": total, "frame": frame, "kf": kf}


def _kf_of(p, clip):
    """clipPtr -> {"items":[(key,framePtr)], "hasbox":{framePtr:bool}}。

    ★ 只在 clipPtr **首次出现**时读；clipPtr 是常驻对象 ⇒ 一名忍者只读一次。
    """
    kf = _KF.get(clip)
    if kf is not None:
        _STAT["hit"] += 1
        return kf
    _STAT["miss"] += 1
    d = A._fq64(p, clip + CLIP_KF, nowait=True)
    items = []
    hasbox = {}
    if d and d > 0x1000:
        entries = A._fq64(p, d + DICT_ENTRIES, nowait=True)
        _cv = A._fast_read_i32(p, [d + DICT_COUNT])
        _STAT["rpc"] += 1
        cnt = _cv[0] if _cv else 0
        if entries and entries > 0x1000 and 0 < cnt <= _MAXKF:
            buf = _rd(p, entries, ENTRY_BASE + cnt * ENTRY_SIZE)
            if buf:
                lim = min(cnt, (len(buf) - ENTRY_BASE) // ENTRY_SIZE)
                for i in range(lim):
                    o = ENTRY_BASE + i * ENTRY_SIZE
                    h = struct.unpack_from("<i", buf, o + E_HASH)[0]
                    if h < 0:
                        continue
                    k = struct.unpack_from("<i", buf, o + E_KEY)[0]
                    fp = struct.unpack_from("<q", buf, o + E_VAL)[0]
                    if fp > 0x1000:
                        items.append((k, fp))
                items.sort(key=lambda x: x[0])
                # ★★★ 关键：**一次性**把全部 frame 的 boxPtr 读出来。
                #   `_fast_read_i32` 支持任意多地址、单次往返，一次就能拿全，
                #   之后 `_pick_frame` 完全本地判断 ⇒ **稳态 0 RPC**。
                #   注意：必须按 **小端 64 位** 拼（低 32 在 +0x18，高 32 在 +0x1c）。
                if items:
                    ws = []
                    for _k, fp in items:
                        ws.append(fp + FRAME_BOX)        # lo
                        ws.append(fp + FRAME_BOX + 4)    # hi
                    pv = A._fast_read_i32(p, ws)
                    _STAT["rpc"] += 1
                    if pv and len(pv) == 2 * len(items):
                        for i, (k_, fp_) in enumerate(items):
                            lo = pv[2 * i] & 0xFFFFFFFF
                            hi = pv[2 * i + 1] & 0xFFFFFFFF
                            u = (hi << 32) | lo
                            # ★ 键必须是 **fp**，不能是 key ——
                            #   同一 clip 内 key 可能重号，用 key 做键会把
                            #   「有框」误套到「空框」帧上。
                            hasbox[fp_] = 0x1000 < u < 0x800000000000
    kf = {"items": items, "hasbox": hasbox}
    _KF[clip] = kf
    if len(_KF) > 512:
        _KF.clear()
        _KF[clip] = kf
    return kf


def _pick_frame(kf, frame, p=None):
    """阶梯查表：取 <= frame 的最大 key，并**跳过 boxPtr=0 的帧继续往前回退**。

    ★★★ 与 `box_live.pick()` 语义**必须完全一致**（老板报过「框一直闪烁」）
    ══════════════════════════════════════════════════════════════════
    实测 `90078_p attack6`（total=48，22 个关键帧）：
        key=0  有框 / key=1 空 / key=2 有框 / key=3 空 / key=4 空
        key=7  有框 / key=9 有框 / key=11 空 / key=25 空 / key=37 空
    ⇒ 部分 key 的 `AnimationFrame.boxData` 就是 **nullptr**。

    `boxPtr=0` 的真实含义是**这一帧没有独立的 AnimationBoxData**，
    不是「框关闭」。真正「攻击框关闭」是 `attack_size` 显式归零。
    若把 boxPtr=0 当「无框」直接返回，受击框会隔帧消失 →
    面板上所有框以 30 Hz 闪烁（历史真实故障）。

    ⇒ 必须**继续往前回退**，取最近一个有 boxPtr 的关键帧。
      与磁盘表 carve 的行为逐位一致（磁盘表里同样是 `box=None`）。
    ══════════════════════════════════════════════════════════════════
    """
    items = kf.get("items") or []
    if not items:
        return None

    # ★★★ `hasbox` 是 chain() 建缓存时**一次 RPC 批量读全**的，本地查表即可
    #   ⇒ 稳态这一整段**零 RPC**。
    hasbox = kf.get("hasbox") or {}

    best = None
    first = None
    for k, fp in items:
        if frame is not None and k > frame:
            break
        if hasbox.get(fp, True):
            if first is None:
                first = (k, fp)
            best = (k, fp)
    if best is not None:
        return best
    # frame 早于首个有框的关键帧：取第一个有框的帧
    if first is not None:
        return first
    # 整段都没有 boxPtr？退到 <= frame 的最后一个 key（内容是空框）
    last = None
    for k, fp in items:
        if frame is None or k <= frame:
            last = (k, fp)
        else:
            break
    return last or items[0]


def box_of(p, frame_ptr, use_cache=True):
    """读并解析一个 AnimationFrame 的 AnimationBoxData。

    缓存键就是 framePtr —— AnimationFrame 是常驻对象，
    指针复用即内容复用 ⇒ 稳态 0 RPC。
    """
    if not frame_ptr or frame_ptr < 0x1000:
        return None
    if use_cache and frame_ptr in _BOX:
        _STAT["hit"] += 1
        return _BOX[frame_ptr]
    _STAT["miss"] += 1
    # 先读 frame 头拿 boxPtr。fb 从 `frame_ptr + FRAME_INDEX` 起，
    # 所以 boxPtr 在 fb 内的偏移 = FRAME_BOX - FRAME_INDEX = 8。
    fb = _rd(p, frame_ptr + FRAME_INDEX, 0x18)
    if not fb or len(fb) < 0x18:
        if use_cache:
            _BOX[frame_ptr] = None
        return None
    boxp = struct.unpack_from("<q", fb, FRAME_BOX - FRAME_INDEX)[0]
    if not boxp or boxp < 0x1000:
        if use_cache:
            _BOX[frame_ptr] = None
        return None
    buf = _rd(p, boxp, BOX_LEN)
    if not buf or len(buf) < BOX_LEN:
        if use_cache:
            _BOX[frame_ptr] = None
        return None
    box = {}
    for nm, off in BOX_FIELDS:
        box[nm] = _vec3(buf, off)
    box["boxMask"] = struct.unpack_from("<i", buf, BOX_MASK)[0]
    box["attackBoxList"] = []
    if use_cache:
        if len(_BOX) > _MAXBOX:
            _BOX.clear()
        _BOX[frame_ptr] = box
    return box


# ---------------------------------------------------------------- 对外
def live_box(st=None, p=None, side="self", use_cache=True):
    """**在线直读**某一侧当前帧的 AnimationBoxData。

    返回
        {"ok": True,  "clip": clipPtr, "total":int, "frame":int,
         "key": key, "box": {...} }
        {"ok": False, "why": "..."}

    ★ 时间复杂度（2026-11-15 优化后）
        · 传入了 st[side]["motion"]（**正常采样路径**）→ **0 RPC**
          （clip/total/frame 全部复用 AL.read 已读到的值）
        · 未传 motion 时自己读         → 2 RPC（mc → tl 四字段）
        · clipPtr 变了                 → +3 RPC（kf/entries/count/boxPtr 批量）
        · 首次见某帧                    → +2 RPC（frame 头 + box 0x200）
    """
    t0 = time.time()
    st = st or A._load()
    if p is None:
        p = st.get("pid") or A.pid(fast=True)
    d = st.get(side) or {}
    actor = d.get("actor")
    if not p or not actor:
        _STAT["fail"] += 1
        return {"ok": False, "why": "无 pid 或 actor"}

    # 换人检测：actor 变了就清该 actor 的旧状态（clip 链已不同）
    own = _OWN.get(actor)
    if own is not None and own.get("pid") != p:
        reset()

    # ★★★ 复用 AL.read 已读到的 motion（零额外 RPC，见 chain 注释）
    c = chain(p, actor, motion=d.get("motion"))
    if not c:
        _STAT["fail"] += 1
        return {"ok": False, "why": "timeline 链断"}

    kf = c["kf"]
    if not kf.get("items"):
        _STAT["fail"] += 1
        return {"ok": False, "why": "keyframes 为空",
                "clip": c["clip"], "total": c["total"], "frame": c["frame"]}

    got = _pick_frame(kf, c["frame"], p=p)
    if not got:
        _STAT["fail"] += 1
        return {"ok": False, "why": "无可查关键帧",
                "clip": c["clip"], "total": c["total"], "frame": c["frame"]}

    key, fptr = got
    # ★★★ key 定型缓存：同一 key 在 clip 内是**唯一**的（稀疏关键帧）
    box = _BYKEY.get((c["clip"], key))
    if box is None:
        box = box_of(p, fptr, use_cache=use_cache)
    if box is None:
        _STAT["fail"] += 1
        return {"ok": False, "why": "box 解不出", "key": key,
                "clip": c["clip"], "total": c["total"], "frame": c["frame"]}

    # ★★★ 2026-11-15：按 **key** 缓存「已解析的框」——
    #   游戏里关键帧是稀疏的（idle 63 帧只有 1~N 个 key），
    #   同一个 key 会连续命中几十拍。缓存后这些拍连 box_of 都不用走。
    _BYKEY[(c["clip"], key)] = box

    _OWN[actor] = {"pid": p, "clip": c["clip"]}
    _STAT["last_ms"] = (time.time() - t0) * 1000.0
    return {"ok": True, "clip": c["clip"], "total": c["total"],
            "frame": c["frame"], "key": key, "box": box,
            "named": _clip_name(p, c["clip"])}


_CLIPNAME = {}


def _clip_name(p, clip):
    """clipPtr -> 名字（缓存；clipPtr 常驻 ⇒ 一名忍者只读 ~130 次，永不重复）。"""
    if not clip:
        return None
    if clip in _CLIPNAME:
        return _CLIPNAME[clip]
    nm = A._fstr(p, A._fq64(p, clip + 0x10, nowait=True) or 0, nowait=True)
    _CLIPNAME[clip] = nm
    if len(_CLIPNAME) > 1024:
        _CLIPNAME.clear()
        _CLIPNAME[clip] = nm
    return nm


# ══════════════════════════════════════════════════════════════════════
# 采样线程用的**零 RPC 快路径**
# ══════════════════════════════════════════════════════════════════════
# 面板 110 Hz，每拍都要框。稳态下「帧号没变 / clip 没变」占绝大多数拍
# （idle 63 帧 @ 30fps ≈ 2 s 才走完一轮，110 Hz 意味着 60+ 拍同帧）。
#
# ⇒ 记住上次的 (actor, clipPtr, frame)，帧号没变就直接返回上次结果，
#   **一次 RPC 都不发**。换忍者时 actor/clipPtr 变 ⇒ 自然 miss ⇒ 重读。
#
# 这样稳态开销 = **0 ms、0 RPC**，对采样率完全无影响。
_LAST = {}      # side -> {"actor","clip","frame","res"}


def live_box_cached(st=None, p=None, side="self"):
    """采样线程专用：帧号未变时直接返回上次结果（**零 RPC**）。

    ★ 返回语义与 live_box 相同。
    ★ 只有 (actor, clipPtr, frame, key) 任一变化时才真正读内存。
    """
    st = st or A._load()
    if p is None:
        p = st.get("pid") or A.pid(fast=True)
    d = st.get(side) or {}
    actor = d.get("actor")
    if not p or not actor:
        return {"ok": False, "why": "无 pid 或 actor"}

    old = _LAST.get(side)
    if old and old.get("actor") == actor and old.get("pid") == p:
        # 帧号可以从 actor_live 已经读到的 motion 里拿（零成本）
        m = d.get("motion") or {}
        fr = m.get("frame")
        # 用 frame + clip 名双重判据（clipPtr 变化一定会伴随 name 或 total 变化）
        if (fr == old.get("frame")
                and m.get("clip") == old.get("clip_name")
                and m.get("total") == old.get("total")):
            _STAT["hit"] += 1
            _STAT["last_ms"] = 0.0
            return old["res"]

    r = live_box(st=st, p=p, side=side)
    if r.get("ok"):
        m = d.get("motion") or {}
        _LAST[side] = {"pid": p, "actor": actor,
                       "frame": m.get("frame"),
                       "clip_name": m.get("clip"),
                       "total": m.get("total"),
                       "res": r}
    return r


def both_cached(st=None, p=None):
    """两侧一起读（零 RPC 快路径）。"""
    st = st or A._load()
    if p is None:
        p = st.get("pid") or A.pid(fast=True)
    return {s: live_box_cached(st=st, p=p, side=s) for s in ("self", "opp")}


def both(st=None, p=None):
    """两侧一起读。返回 {"self":..., "opp":...}。"""
    st = st or A._load()
    if p is None:
        p = st.get("pid") or A.pid(fast=True)
    return {s: live_box(st=st, p=p, side=s) for s in ("self", "opp")}


# ---------------------------------------------------------------- 自检
def selftest():
    import box_live as B
    st = A._load()
    p = st.get("pid") or A.pid()
    print("pid = %r" % p)
    for side in ("self", "opp"):
        d = st.get(side) or {}
        rid = d.get("resID")
        r = live_box(st=st, p=p, side=side)
        print("\n%-5s rid=%-10r  online_ok=%s why=%r  %.1f ms"
              % (side, rid, r.get("ok"), r.get("why"), _STAT["last_ms"]))
        if not r.get("ok"):
            continue
        box = r["box"]
        print("      clip=%r total=%s frame=%s key=%s"
              % (r.get("named"), r["total"], r["frame"], r["key"]))
        for nm in ("attack_pos", "attack_size", "hurt_pos0", "hurt_size0"):
            print("      %-11s %s" % (nm, box[nm]))
        # 与磁盘表同帧比对
        clips = B.load(rid) if rid else None
        if clips:
            fr = B.pick(clips.get(r.get("named")) or {}, r["frame"]) if r.get("named") in clips else None
            if fr and fr.get("box"):
                print("      --- 磁盘表同帧 ---")
                for nm in ("attack_pos", "attack_size", "hurt_pos0", "hurt_size0"):
                    a1 = box[nm]
                    a2 = fr["box"][nm]
                    same = all(abs(a1[k] - a2[k]) < 1e-4 for k in "xyz")
                    print("      %-11s %s  %s" % (nm, a2, "一致" if same else "★不一致"))
    print("\nSTAT =", _STAT, " KF缓存=%d BOX缓存=%d" % (len(_KF), len(_BOX)))

    # 稳态耗时（零 RPC 快路径）
    print("\n--- 稳态 200 拍（零 RPC 快路径，应 0 ms / 0 RPC）---")
    import actor_live as AL
    AL.read(st=st, p=p)
    for _ in range(3):
        both_cached(st=st, p=p)
    rpc0 = _STAT["rpc"]
    t0 = time.time()
    for _ in range(200):
        both_cached(st=st, p=p)
    ms = (time.time() - t0) * 1000 / 200
    print("平均 %.3f ms/拍   RPC 增量 = %d   hit=%d"
          % (ms, _STAT["rpc"] - rpc0, _STAT["hit"]))

    # 冷启动（清缓存 + 无 st 快照）模拟「刚换忍者」
    print("\n--- 换忍者冷启动（清缓存，模拟首拍）---")
    reset()
    _LAST.clear()
    t0 = time.time()
    r = both(st=st, p=p)
    print("首拍 %.1f ms   self_ok=%s opp_ok=%s"
          % ((time.time() - t0) * 1000, r["self"].get("ok"), r["opp"].get("ok")))


if __name__ == "__main__":
    selftest()