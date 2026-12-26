# -*- coding: utf-8 -*-
"""carve_boxes.py —— 从任意 actor 实时 carve 逐帧判定框表

════════════════════════════════════════════════════════════════════════
为什么重写而不用 tools/adcarve
════════════════════════════════════════════════════════════════════════
`单机版火影/tools/adcarve.c` 的链是硬编码的：

    class[base+0xc5f2868] → statics[+0xb8] → scene[+0x0] → mgr[+0xc8] → player[+0x80]

其中 `base+0xc5f2868` 是**上一版**的静态偏移，游戏更新后失效；而且它只能
carve「我方」那一个 actor。

本脚本改成从 `addr_live` 已经定位好的 actor 出发，不依赖任何静态偏移：

    actor + 0x70  m_actorData          → ActorData
    actorData + 0x130 clipsDataList    → List<AnimationClipData>
    actorData + 0x128 clipsData        → Dictionary<string, AnimationClipData>（回退）

    AnimationClipData:
        +0x10  name            il2cpp String
        +0x20  totalframes     int32
        +0x24  renderframes    int32
        +0x28  loop            bool
        +0x30  keyframes       Dictionary<int, AnimationFrame>

    Dictionary 布局：+0x18 entries 数组, +0x20 count
        entry 24B: hash(4) next(4) key(4) pad(4) value(8)，元素从 +0x20 起

    AnimationFrame:
        +0x10  index           int32
        +0x14  eventType       int32
        +0x18  boxData         → AnimationBoxData

    AnimationBoxData（0x200 字节）:
        +0x10 attack_pos  +0x40 attack_size   +0x70 weapon_pos  +0xa0 weapon_size
        +0xd0 hurt_pos0   +0x100 hurt_size0   +0x130 hurt_pos1  +0x160 hurt_size1
        +0x190 hurt_pos2  +0x1c0 hurt_size2   +0x1f0 AttackBoxList  +0x1f8 boxMask

    FScalar：每分量 16 B = int64 值 + int64 flag，值 = raw / 2^32

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    py carve_boxes.py                    # carve 双方，各自落盘
    py carve_boxes.py --side opp         # 只 carve 对手
    py carve_boxes.py --out ../models/box_tables

输出格式与 `models/box_tables/boxes_<resID>.json` 完全一致，
可直接被 `box_live.load()` 读取。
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

import addr_live as A  # noqa: E402

# ---- 偏移（全部来自 il2cpp/KiHan_dump.cs）
ACTOR_DATA = 0x70
AD_CLIPS_LIST = 0x130
AD_CLIPS_DICT = 0x128

CLIP_NAME = 0x10
CLIP_TOTAL = 0x20
CLIP_RENDER = 0x24
CLIP_LOOP = 0x28
CLIP_KF = 0x30

FRAME_INDEX = 0x10
FRAME_EVENT = 0x14
FRAME_BOX = 0x18

BOX_FIELDS = (
    ("attack_pos", 0x10), ("attack_size", 0x40),
    ("weapon_pos", 0x70), ("weapon_size", 0xa0),
    ("hurt_pos0", 0xd0), ("hurt_size0", 0x100),
    ("hurt_pos1", 0x130), ("hurt_size1", 0x160),
    ("hurt_pos2", 0x190), ("hurt_size2", 0x1c0),
)
BOX_MASK = 0x1f8
BOX_ATKLIST = 0x1f0

SC = float(1 << 32)


_RD = {"r": None, "tried": 0.0}


# carve 专用连接 key（与 HUD 主循环 "default"、道具线程 "item" 完全隔离）
_CARVE_KEY = "carve"


def _reader():
    """★ carve 专用：独立连接 + 长期复用。

    ══════════════════════════════════════════════════════════════════
    ★★★ 2026-11-13 修（老板报的「面板卡死，过一会自己好，然后再卡」）
    ══════════════════════════════════════════════════════════════════
    carve 一个 actor 要读上千次 RPC、耗时 30~40 s。原来它和 HUD 共用
    `"default"` 连接，carve 期间 HUD 的道具线程完全拿不到 socket：
        bg(n=157 stuck=7.9s)   ← 单拍阻塞 7.9 秒
        [hud] 6 fps            ← 界面冻结
    等 carve 结束（30 s 后）连接空出来，界面恢复 —— 就是老板看到的
    「过一会自己好，然后再卡」。

    修法：carve 走独立的 `"carve"` 连接（nrtread 支持按 key 多路），
    与主循环/道具线程互不影响。另加**每次 RPC 后 sleep 0.5 ms**，
    避免把设备带宽吃满（carve 不需要快，只要不打扰 HUD）。
    ══════════════════════════════════════════════════════════════════
    """
    if _RD["r"] is not None:
        return _RD["r"]
    try:
        import nrtread as NR
        r = NR.open_reader(_CARVE_KEY, timeout=3.0)
    except Exception:
        r = A._fast()
    _RD["r"] = r
    return r


def rdb(p, addr, ln):
    """读一块内存。★ 走 read_i32 批量读，不用 block_bin。

    ══════════════════════════════════════════════════════════════════
    实测对比（nrtread，pid 6682）：
        read_i32 2 个地址         0.74 ms
        block_bin 0x200（512 B）  45.4 ms   ← 慢 60 倍！
    ══════════════════════════════════════════════════════════════════
    `block_bin` 对小长度有固定 40+ ms 开销（TCP 往返 + Nagle），
    而 carve 一个 actor 要读 500+ 个 box、300+ 个 frame，
    用 block_bin = 40 s 以上；用 read_i32 批量 = 1 s 以内。

    实现：把 [addr, addr+ln) 按 4 字节切成 int32 地址列表，
    一次 read_i32 全拿回来，再按小端拼成 bytes。
    """
    r = _reader()
    if r is not None:
        try:
            n = (ln + 3) // 4
            addrs = [addr + i * 4 for i in range(n)]
            vals = r.read_i32(addrs)
            # ★ 限速：carve 不需要快，让出带宽给 HUD（144 Hz 主循环）
            time.sleep(0.0005)
            if vals and len(vals) == n:
                return struct.pack("<%dI" % n,
                                   *[x & 0xFFFFFFFF for x in vals])[:ln]
        except Exception:
            _RD["r"] = None
    return A.rd(p, addr, ln)


def _q32(buf, off):
    """从已读出的 buffer 里解一个 FScalar（int64 值 + int64 flag）。"""
    if off + 16 > len(buf):
        return 0.0
    raw, flag = struct.unpack_from("<qQ", buf, off)
    return round(raw / SC, 6) if flag else 0.0


def _vec3(buf, off):
    return {"x": _q32(buf, off), "y": _q32(buf, off + 16), "z": _q32(buf, off + 32)}


def _list(p, lst):
    """List<T> → [元素指针]。"""
    if not lst or lst < 0x1000:
        return []
    items = A._fq64(p, lst + 0x10)
    size = A.i32(p, lst + 0x18)
    if not items or not size or not (0 < size < 1024):
        return []
    return [A._fq64(p, items + 0x20 + i * 8) for i in range(size)]


def _dict_entries(p, d):
    """Dictionary<int, T> → [(key, value)]。

    ★ 性能（2026-11-13）：必须**整块读** entries 数组再本地解析。
      原来逐 entry 用 dd 读（每个 entry 3 次 adb 往返），一个 clip 上百帧
      × 每帧 3 读 = 数百次往返 × 40 ms，单个 clip 就要 10 s 以上，整个 actor 卡死。
      整块读后一个 clip 只要 1~2 次。
    """
    if not d or d < 0x1000:
        return []
    entries = A._fq64(p, d + 0x18)
    count = A.i32(p, d + 0x20)
    if not entries or not count or not (0 < count < 8192):
        return []
    elen = A.i32(p, entries + 0x18) or count
    elen = min(elen, 8192)
    need = 0x20 + elen * 24
    buf = rdb(p, entries, need)
    if not buf or len(buf) < 0x20:
        return []
    out = []
    n = min(elen, (len(buf) - 0x20) // 24)
    for i in range(n):
        off = 0x20 + i * 24
        h = struct.unpack_from("<i", buf, off)[0]
        if h < 0:
            continue
        key = struct.unpack_from("<i", buf, off + 8)[0]
        val = struct.unpack_from("<q", buf, off + 16)[0]
        if val > 0x1000:
            out.append((key, val))
        if len(out) >= count:
            break
    return out


def carve_actor(p, actor, verbose=True):
    """carve 一个 actor 的全部 clip 框表。返回与 boxes_*.json 同格式的 list。"""
    # ★★★ 2026-11-15 修（老板「又换忍者又没有框」）
    # ══════════════════════════════════════════════════════════════════
    # **入口必须校验 p**。
    # 后台 worker 从 `A.pid(fast=True)` 拿 pid，而面板进程里 `_PIDC`
    # 可能还是空的 ⇒ p=None。此时 `A._fq64(None, addr)` / `A.i32(None, ...)`
    # 全部返回 None，逐 clip 全被跳过，函数**静默返回 []**。
    # 上层只看到「0 clip」——看起来像「actor 还没就绪」，
    # 实际是「pid 是 None」。日志实测连报 8 次「0 clip 下次重试」。
    # 这里直接抛异常，让上层区分「参数错」和「数据未就绪」。
    # ══════════════════════════════════════════════════════════════════
    if not p:
        raise RuntimeError("carve_actor: pid 为空（调用方未取到 pid）")
    if not actor or actor < 0x1000:
        return []
    ad = A._fq64(p, actor + ACTOR_DATA)
    if not ad or ad < 0x1000:
        if verbose:
            print("   actor+0x70 无 actorData")
        return []

    # 优先 List，回退 Dictionary
    clips_ptr = _list(p, A._fq64(p, ad + AD_CLIPS_LIST))
    src = "list"
    if not clips_ptr:
        d = A._fq64(p, ad + AD_CLIPS_DICT)
        clips_ptr = [v for _k, v in _dict_entries(p, d)]
        src = "dict"
    if verbose:
        print("   actorData=%#x  clips=%d（%s）" % (ad, len(clips_ptr), src))
    if not clips_ptr:
        return []

    out = []
    for ci, clip in enumerate(clips_ptr):
        # ★★★ 2026-11-13 修（HUD 日志：`int() argument must be ... not 'NoneType'`）
        #   carve 跑 30~40 s，期间 actor 可能被 GC / 换场景，clip 指针失效后
        #   `A.i32` 返回 None，`int()` 转换直接抛异常，整个 carve 白跑。
        #   这里对每个 clip 做独立 try，坏 clip 跳过，不影响其它。
        if not clip or clip < 0x1000:
            continue
        try:
            name = A._fstr(p, A._fq64(p, clip + CLIP_NAME) or 0)
            total = A.i32(p, clip + CLIP_TOTAL)
            render = A.i32(p, clip + CLIP_RENDER)
            if total is None or render is None:
                continue
            loop = rdb(p, clip + CLIP_LOOP, 1)
            loop = bool(loop[0]) if loop else False
            kf = A._fq64(p, clip + CLIP_KF)
            entries = _dict_entries(p, kf)
        except Exception:
            continue
        if not name:
            continue

        frames = []
        for key, frame in entries:
            fb = rdb(p, frame + FRAME_INDEX, 0x18)
            if len(fb) < 0x18:
                continue
            idx = struct.unpack_from("<i", fb, 0)[0]
            ev = struct.unpack_from("<i", fb, 4)[0]
            boxp = struct.unpack_from("<q", fb, 8)[0]
            box = None
            if boxp and boxp > 0x1000:
                buf = rdb(p, boxp, 0x200)
                if len(buf) >= 0x200:
                    box = {}
                    for nm, off in BOX_FIELDS:
                        box[nm] = _vec3(buf, off)
                    box["boxMask"] = struct.unpack_from("<i", buf, BOX_MASK)[0]
                    box["attackBoxList"] = []   # 实测三名忍者全空
            frames.append({"key": key, "index": idx, "event": ev, "box": box})

        out.append({
            "name": name, "totalframes": total, "renderframes": render,
            "loop": loop, "nkf": len(frames), "frames": frames,
        })
        if verbose and (ci % 20 == 0 or ci == len(clips_ptr) - 1):
            nb = sum(1 for f in frames if f["box"])
            print("   [%2d/%2d] %-24s total=%-4s 帧=%-3d 带框=%d"
                  % (ci + 1, len(clips_ptr), name, total, len(frames), nb))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", choices=["self", "opp", "both"], default="both")
    ap.add_argument("--items", action="store_true",
                    help="carve 场上全部场外道具（通灵/秘卷/陷阱），按 resID 去重")
    ap.add_argument("--resid", default="", help="只 carve 指定 resID 的道具")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "models", "box_tables"))
    ap.add_argument("--dry", action="store_true", help="只打印不落盘")
    a = ap.parse_args()

    st = A.ensure(verbose=True)
    p = st.get("pid") or A.pid()
    os.makedirs(a.out, exist_ok=True)

    # ---- 场外道具模式 ----
    if a.items or a.resid:
        import item_live as IT
        pairs = []
        for side in ("self", "opp"):
            act = (st.get(side) or {}).get("actor")
            if not act:
                continue
            mv = A._fq64(p, act + A.ACTOR_MOVE)
            sc = A._fq64(p, mv + A.MOVE_SCENE) if mv else 0
            if not sc:
                continue
            mgr = A._fq64(p, sc + IT.SCENE_ITEMMGR)
            if mgr:
                pairs = IT.dict_items(p, A._fq64(p, mgr + IT.IM_DICT))
            break
        print("场上道具 %d 个" % len(pairs))

        # 按 resID 去重（同一个通灵会有多个实例）
        seen = {}
        for k, act in pairs:
            rid = A._fstr(p, A._fq64(p, act + IT.ITEM_RESID) or 0)
            if not rid:
                logic = A._fstr(p, A._fq64(p, act + IT.ITEM_LOGICRESID) or 0)
                rid = logic.split("_")[0] if logic and "_" in logic else logic
            if not rid:
                continue
            if a.resid and rid != a.resid:
                continue
            if rid not in seen:
                seen[rid] = act
        print("待 carve resID：%s" % list(seen))
        for rid, act in seen.items():
            print("\n=== 道具 resID=%r actor=%#x ===" % (rid, act))
            clips = carve_actor(p, act, verbose=True)
            if not clips:
                print("   carve 失败（0 clip）")
                continue
            nf = sum(len(c["frames"]) for c in clips)
            nb = sum(1 for c in clips for f in c["frames"] if f["box"])
            print("   → %d clip / %d 帧 / %d 带框帧" % (len(clips), nf, nb))
            if a.dry:
                continue
            path = os.path.join(a.out, "boxes_%s.json" % rid)
            with open(path, "w", encoding="utf-8") as f:
                json.dump(clips, f, ensure_ascii=False)
            print("   [written] %s" % path)
        return 0

    sides = ["self", "opp"] if a.side == "both" else [a.side]
    for side in sides:
        d = st[side]
        resid = d.get("resID")
        actor = d.get("actor")
        print("\n=== %s  resID=%r  actor=%#x ===" % (side, resid, actor or 0))
        if not actor:
            print("   无 actor")
            continue
        clips = carve_actor(p, actor, verbose=True)
        if not clips:
            print("   carve 失败（0 clip）")
            continue
        nf = sum(len(c["frames"]) for c in clips)
        nb = sum(1 for c in clips for f in c["frames"] if f["box"])
        print("   → %d clip / %d 帧 / %d 带框帧" % (len(clips), nf, nb))
        if a.dry:
            continue
        path = os.path.join(a.out, "boxes_%s.json" % resid)
        with open(path, "w", encoding="utf-8") as f:
            json.dump(clips, f, ensure_ascii=False)
        print("   [written] %s" % path)


if __name__ == "__main__":
    main()
