# -*- coding: utf-8 -*-
"""actor_live.py —— 阶段 1：实时状态读取层（坐标 / 朝向 / 当前 clip / 当前帧 / 动作 ID）

════════════════════════════════════════════════════════════════════════
它解决什么
════════════════════════════════════════════════════════════════════════
判定盒要在面板上画出来，缺的不是「框的形状」（静态表已有 1067 帧），
而是「**这一拍角色在放哪个 clip、放到第几帧、朝哪边、站在哪**」。
本模块就提供这四件事，一次批量读 11.7 ms。

════════════════════════════════════════════════════════════════════════
读取链路（全部来自 il2cpp/KiHan_dump.cs，偏移已实测验证）
════════════════════════════════════════════════════════════════════════
    addr_live.ensure()            → self/opp 的 actor + tf 地址
    KHTransform  + 0x80  m_position    Q32.32 ×3 = (x, 离地高度, 纵深)
    KHTransform  + 0x1a8 m_direction   int32（站立时实测 -1，翻转未观察到）
    KHPlayerActor+ 0x298 m_motionCom   → KHMotionComponent
    motionCom    + 0x38  m_timeline    → MotionTimeline
    timeline     + 0x38  m_totalframes int32
    timeline     + 0x3c  m_currentframe int32  ★ 当前动画帧
    timeline     + 0x20  m_clipData    → AnimationClipData
    clipData     + 0x10  name          il2cpp String
    KHPlayerActor+ 0x388 m_playerModel → PlayerModel
    PlayerModel  + 0x5a0 (prev<<32 | cur) actionID 镜像（一次 8 字节读）

════════════════════════════════════════════════════════════════════════
帧号 ↔ keyframes 对齐（阶段 1.1 已验证，2026-11-13）
════════════════════════════════════════════════════════════════════════
实测 self(resID 90421) clip='idle' total=73，框表里 `90421/idle` totalframes 也是 73
→ **MotionTimeline.m_totalframes == AnimationClipData.totalframes，同一坐标系**。

因此 `m_currentframe` **直接就是 keyframes 的 key**，不需要任何换算。

查表规则（框表 key 是稀疏的，比如 idle 只有 key=0）：
    hit = max{ k ∈ keys : k <= frame }     ← 阶梯保持（前一个关键帧的状态延续）

clip 末帧的 key 会等于 total（实测 58 个 clip 是这样），属于正常标记，不越界。

════════════════════════════════════════════════════════════════════════
用法
════════════════════════════════════════════════════════════════════════
    import actor_live
    st = actor_live.read()        # {'self': {...}, 'opp': {...}, 'dist': ..., 'ok': True}
    print(st['self']['clip'], st['self']['frame'], st['self']['pos'])

    py actor_live.py              # 连读 10 拍，打印 clip/frame 变化
    py actor_live.py --hz 20 --sec 3
    py actor_live.py --json       # 单拍完整 JSON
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

# ---- 偏移（与 addr_live 保持一致，集中在这里便于核对）
TF_POS = A.TF_POS
TF_DIR = A.TF_DIR
ACTOR_MOTION = A.ACTOR_MOTION
ACTOR_MODEL = A.ACTOR_MODEL
ACTOR_RESID = A.ACTOR_RESID
MOTION_TIMELINE = A.MOTION_TIMELINE
MOTION_NAME = A.MOTION_NAME
TL_TOTAL = A.TL_TOTAL
TL_FRAME = A.TL_FRAME
TL_CLIP = A.TL_CLIP
CLIP_NAME = A.CLIP_NAME
CLIP_TOTAL = A.CLIP_TOTAL

MODEL_AID_MIRROR = 0x5a0     # PlayerModel: (prev<<32 | cur) actionID

# 动作 ID → 名字（models/action_ids.json 标定，见 docs/HITBOX_CD_STATUS.md §6）
AID_NAMES = {
    (0, 0): "idle",
    (4, 2): "attack",
    (6, 3): "behurt",
    (37, 2): "skill2",
    (38, 2): "skill1",
    (39, 2): "skill3",
    (40, 2): "scroll",
    (41, 2): "summon",
}


_PCHAIN = {}   # side -> {actor, mc, pm, tl, clip}  指针链缓存（actor 变了自动失效）
_CLIPNAME = {} # side -> (clip_ptr, clip_name)        clip 名按指针缓存


def _batch(p, addrs):
    """一次 read_i32 批量读；失败返回 None。"""
    r = A._fast()
    if r is None:
        return None
    try:
        v = r.read_i32(addrs)
        return v if len(v) == len(addrs) else None
    except Exception:
        A._RD["r"] = None
        return None


def _q32(vals, i):
    """从批量结果里取一个 Q32.32（hi, lo 两个 int32）。"""
    hi, lo = vals[i], vals[i + 1] & 0xFFFFFFFF
    return hi + lo / 4294967296.0


def _i64(vals, i):
    """从批量结果里拼一个 int64（hi, lo）。"""
    hi, lo = vals[i], vals[i + 1] & 0xFFFFFFFF
    u = ((hi & 0xFFFFFFFF) << 32) | lo
    return u - (1 << 64) if u >= (1 << 63) else u


def _side(st, p, side):
    """读单侧：pos / dir / clip / frame / total / actionID。

    ★ 性能（2026-11-13）：全部合并成 **一次** read_i32 批量读。
      原来逐字段调 _fq64/_fstr，每个字段一次 RPC，实测 228 ms；
      合并后实测 5~8 ms。
    """
    tf = st[side]["tf"]
    actor = st[side]["actor"]
    out = {"actor": actor, "tf": tf, "resID": st[side].get("resID")}

    # ---- 第一轮：拿指针链（motionCom / timeline / clipData / playerModel）
    #     ★ 2026-11-13 优化：mc / pm 两跳并行读（一次 read_i32 拿 4 个 int32），
    #       tl / clip 用缓存（只有 clip 切换时才变），整体从 4 次 RPC 降到 1~2 次。
    #       原来串行 4 跳 = 4 × ~2 ms = 8 ms，144 Hz 需要 6.94 ms/拍，差一点。
    pc = _PCHAIN.get(side)
    if pc and pc.get("actor") == actor:
        mc, pm = pc["mc"], pc["pm"]
    else:
        v = _batch(p, [actor + ACTOR_MOTION + 4, actor + ACTOR_MOTION,
                       actor + ACTOR_MODEL + 4, actor + ACTOR_MODEL])
        if v and len(v) == 4:
            mc = _i64(v, 0)
            pm = _i64(v, 2)
        else:
            mc = A._fq64(p, actor + ACTOR_MOTION, nowait=True)
            pm = A._fq64(p, actor + ACTOR_MODEL, nowait=True)
        # ★ 合并更新，不能整体替换（否则会冲掉已缓存的 tl/clip）
        d = _PCHAIN.setdefault(side, {})
        if d.get("actor") != actor:
            d.clear()
            _CLIPNAME.pop(side, None)
        d.update({"actor": actor, "mc": mc, "pm": pm})
    if not pm or pm < 0x1000:
        pm = st[side].get("model")
    # ★ 2026-11-13：tl 和 clip 指针按 actor 缓存（同一 actor 长期不变）。
    #   原来每拍 2 次 _fq64（各 ~0.5 ms）+ clip 名解析，是 6 ms/拍 的主要来源。
    # ★ tl 按 mc 缓存（同一 motionCom 的 timeline 恒定）；
    #   **clip 必须每拍读** —— 动作切换时 clipData 指针会变，
    #   若缓存 clip 就会一直用旧动作的框表（实测表现为「动作不更新」甚至 clip=None）。
    pc2 = _PCHAIN.get(side) or {}
    if pc2.get("mc") == mc and pc2.get("tl"):
        tl = pc2["tl"]
    else:
        tl = A._fq64(p, mc + MOTION_TIMELINE, nowait=True) if mc and mc > 0x1000 else 0
    # ★★★ 2026-11-15 性能（老板：「非常卡顿，帧率和采样率也低」）
    #   原来这里 `clip = A._fq64(p, tl + TL_CLIP)` 是**每拍单独一次 RPC**，
    #   而下面第二轮的 `_batch` 紧接着又要读 tl+TL_TOTAL / tl+TL_FRAME。
    #   三次读全在同一个 timeline 结构里，完全可以**并进同一批量**。
    #   实测 AL.read 一次要发 22 次 RPC（每次 1.18 ms）= 26 ms，
    #   这就是采样率掉到 64 Hz 的真凶。
    #   改法：clip 不在这里读，挪到第二轮 add() 里一起批量拿。
    clip = 0
    if mc:
        d = _PCHAIN.setdefault(side, {})
        d.update({"actor": actor, "mc": mc, "tl": tl})

    # ---- 第二轮：一次性批量读所有标量
    addrs, plan = [], []

    def add(addr, kind, key):
        plan.append((len(addrs), kind, key))
        if kind == "q32":
            addrs.extend([addr + 4, addr])
        elif kind == "i64":
            addrs.extend([addr + 4, addr])
        else:
            addrs.append(addr)

    for k in range(3):
        add(tf + TF_POS + k * 16, "q32", "pos%d" % k)
    add(tf + TF_DIR, "i32", "dir")
    if tl:
        add(tl + TL_TOTAL, "i32", "total")
        add(tl + TL_FRAME, "i32", "frame")
        # ★★★ 2026-11-15：clip 指针并入同一批量（原来是单独的 1 次 RPC）
        add(tl + TL_CLIP, "i64", "clip")
    # ★ 缓存命中时 clip 名已经知道，不必再读 clip_str（省 1 次 RPC + 1 次字符串解析）
    _cached_name = None
    _ck = _CLIPNAME.get(side)
    if pm and pm > 0x1000:
        add(pm + MODEL_AID_MIRROR, "i32", "aid_cur")
        add(pm + MODEL_AID_MIRROR + 4, "i32", "aid_prev")

    vals = _batch(p, addrs)
    if vals is None:
        # 批量失败：退回逐字段（慢但能出数）
        # ★★★ 2026-11-15：兜底路径**绝不许走 dd**。
        #   A.f64 / A.i32 / A.motion_of 全走 dd（fork toybox，单次 120 s×4 重试）。
        #   采样线程走到这里就是「面板卡死」。
        #   现在直接返回空，让上层判 ok=False，下一拍重试。
        out["pos"] = (0.0, 0.0, 0.0)
        out["dir"] = None
        out["motion"] = None
        out["_batch_fail"] = True
        return out

    got = {}
    for idx, kind, key in plan:
        if kind == "q32":
            got[key] = _q32(vals, idx)
        elif kind == "i64":
            got[key] = _i64(vals, idx)
        else:
            got[key] = vals[idx]

    out["pos"] = tuple(round(got.get("pos%d" % k, 0.0), 4) for k in range(3))
    out["dir"] = got.get("dir")

    total, frame = got.get("total"), got.get("frame")
    # ★★★ 2026-11-15：clip 现在来自同一批量结果（不再单独 RPC）
    clip = got.get("clip") or 0
    m = None
    if total is not None and 1 <= total <= 400 and frame is not None \
            and 0 <= frame <= total + 8:
        m = {"timeline": tl, "total": total, "frame": frame, "clip": None,
             "clip_ptr": clip,
             "clip_total": got.get("clip_total")}
        # ★★★ 2026-11-15 性能：**优先用缓存**（clip 指针是常驻对象，
        #   同一 clip 名只解析一次）。_ck 在批量读之前就取好了。
        if _ck and _ck[0] == clip:
            m["clip"] = _ck[1]
        if not m["clip"] and clip and clip > 0x1000:
            nm = A._fstr(p, A._fq64(p, clip + CLIP_NAME, nowait=True) or 0,
                         nowait=True)
            m["clip"] = nm
            if nm:
                _CLIPNAME[side] = (clip, nm)
        if not m["clip"]:
            m["clip"] = A._fstr(p, A._fq64(p, mc + MOTION_NAME, nowait=True) or 0,
                                nowait=True)
    out["motion"] = m
    # ★ 读不出 motion 说明缓存可能指向失效的指针链 —— 清掉，下次强制重读
    if not m:
        _PCHAIN.pop(side, None)
        _CLIPNAME.pop(side, None)

    ac, ap = got.get("aid_cur"), got.get("aid_prev")
    if ac is not None and ap is not None and 0 <= ac < 10000 and 0 <= ap < 10000:
        out["aid_cur"], out["aid_prev"] = ac, ap
    return out


def read(st=None, p=None):
    """读双方实时状态。约 11~15 ms（nrtread 快通道）。"""
    st = st or A.ensure(verbose=False)
    p = p or st.get("pid") or A.pid(fast=True)
    out = {"pid": p, "t": time.time(), "ok": True, "src": "nrtread"}
    for side in ("self", "opp"):
        try:
            d = _side(st, p, side)
            out[side] = d
            # ★ 2026-11-13：motion 读不出（clip=None）说明 actor 地址已失效。
            #   原来只查 pos，而 GC 后残留坐标照样读得出正常值 → 永不触发重定位
            #   → 面板永久「无判定框数据」。这里把 clip 缺失也算不 ok。
            if not d.get("motion") or not (d.get("motion") or {}).get("clip"):
                out["ok"] = False
                out.setdefault("why", []).append(
                    "%s 无 motion（actor 地址可能已失效）" % side)
        except Exception as e:
            out[side] = {"error": str(e)[:120]}
            out["ok"] = False
            out.setdefault("why", []).append("%s 读取异常：%s" % (side, str(e)[:80]))

    s_, o_ = out["self"].get("pos"), out["opp"].get("pos")
    if s_ and o_:
        dx = s_[0] - o_[0]
        dz = (s_[2] - o_[2]) * (2.0 ** 0.5)
        out["dx"] = round(dx, 4)
        out["dep_self"] = round(s_[2] * (2.0 ** 0.5), 4)
        out["dep_opp"] = round(o_[2] * (2.0 ** 0.5), 4)
        out["hself"] = round(s_[1], 4)
        out["hopp"] = round(o_[1], 4)
        out["dist"] = round((dx * dx + dz * dz) ** 0.5, 4)
    else:
        out["ok"] = False
    return out


def aid_name(aid, atype=None):
    if atype is not None and (aid, atype) in AID_NAMES:
        return AID_NAMES[(aid, atype)]
    for (a, _t), nm in AID_NAMES.items():
        if a == aid:
            return nm
    return "aid%d" % aid if aid is not None else "-"


def brief(st):
    """一行摘要，便于循环里刷屏。"""
    def one(side):
        d = st.get(side) or {}
        m = d.get("motion") or {}
        pos = d.get("pos")
        ps = "(%.2f,%.2f,%.2f)" % pos if pos else "(—)"
        return "%s %s %s %s/%s aid=%s" % (
            side, ps, d.get("resID") or "-",
            m.get("clip") or "-", m.get("frame") if m.get("frame") is not None else "-",
            d.get("aid_cur"))
    return "%s | %s | dist=%s" % (one("self"), one("opp"), st.get("dist"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--hz", type=float, default=10.0)
    ap.add_argument("--sec", type=float, default=3.0)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()

    try:
        st = A.ensure(verbose=True)
    except A.NotInBattle as e:
        print("[actor] 未进战斗：%s" % e)
        return 1

    if a.json:
        print(json.dumps(read(st), ensure_ascii=False, indent=1, default=str))
        return 0

    n = max(1, int(a.hz * a.sec))
    dt = 1.0 / a.hz
    t0 = time.time()
    prev = None
    for i in range(n):
        s = read(st)
        line = brief(s)
        if line != prev:
            print("[%2d] %s" % (i, line), flush=True)
            prev = line
        time.sleep(dt)
    el = time.time() - t0
    print("\n%d 拍 / %.2f s = %.1f Hz（含 sleep）" % (n, el, n / el))


if __name__ == "__main__":
    sys.exit(main() or 0)
