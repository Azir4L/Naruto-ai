"""奥义点：**计数器**假设（v24）

为什么换假设
  前面所有扫描都假定「内存里的值 == 当前奥义点数」（4/3/2/1）。
  但每一轮都出现同一个现象：4→3 能筛出几十~几十万个，3→2 全部归零。
  如果字段真等于点数，3→2 应当同样保留。
  → 说明它是别的东西。最自然的解释：**消耗计数器**，
     奥义点显示 = 4 - counter，于是内存值是 0(4点) → 1(3点) → 2(2点) → 3(1点)。

判据
  A(4点) → B(3点) → C(2点) → D(1点)
  要求 B == A±1 且 C == B±1 且 D == C±1（int32 与 float32 各测一遍），
  符号全程一致（全 +1 或全 -1）。

三条硬约束（延续 m11943）
  ①每级降点先视觉确认（连续两次读数一致）；②降点没发生就立刻中止；
  ③每级读完再确认一次，前后一致才算同一状态。

用法
  py orb_counter.py            # 扫全部匿名段（2342 MB / 约 45 s）
  py orb_counter.py --arena    # 只扫 fighter 所在 arena 段
"""
import sys
import time

import numpy as np

import fastshot as F
import nrt_state as S
import nrtnet
import orb_arena as OA
import orb_world2 as W
import panel as P
import relaunch as R

CD_SUB = 5.2
CHUNK_MB = 24
MIN_MB = 0.2          # 跳过极小的段（多半是分配器元数据）


def read_segs(rd, segs):
    """返回 (addrs uint64[], vals int32[])，地址与值一一对应。"""
    addrs, vals = [], []
    for lo, ln in segs:
        off = 0
        while off < ln:
            n = min(CHUNK_MB * 1048576, ln - off)
            n4 = (n // 4) * 4
            if n4 >= 4:
                d, bad = rd.read_block(lo + off, n4)
                m = (len(d) // 4) * 4
                if m >= 4:
                    k = m // 4
                    addrs.append((lo + off) + np.arange(k, dtype=np.uint64) * np.uint64(4))
                    vals.append(np.frombuffer(d[:m], np.int32).copy())
            off += n
    if not addrs:
        return np.zeros(0, np.uint64), np.zeros(0, np.int32)
    return np.concatenate(addrs), np.concatenate(vals)


def drop(act, want):
    """把奥义点降一级并视觉确认，返回 ok。"""
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if F.state()["orbs"] < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.5)
    ok, n, det = OA.orbs_stable(want, tries=18, gap=0.16)
    print("   降点 %d -> %d：tapped=%s confirmed=%s（%s）" % (before, n, got, ok, OA.fmt(det)))
    return ok and got


def main(mode="anon"):
    rd = W.setup()
    act = nrtnet.ActClient()
    pid = S._pid_int()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    if mode == "arena":
        _p, lo, ln = OA.arena()
        segs = [(lo, ln)]
    else:
        segs = [(lo, ln) for lo, ln in W.anon_segs(pid, max_mb=400)
                if ln >= MIN_MB * 1048576]
    print("[counter] %d 段 / %.1f MB" % (len(segs), sum(n for _, n in segs) / 1048576.0))

    R.tap(*P.HUD_RESET, wait=2.0)
    if not OA.orbs_stable(4, tries=18, gap=0.16)[0]:
        print("!! 起点不是 4 点，中止")
        return

    snap = {}
    t0 = time.time()
    addrs, v4 = read_segs(rd, segs)
    snap[4] = v4
    print("   A(orbs=4) 读 %.2fs  槽 %d" % (time.time() - t0, len(v4)))
    if not OA.orbs_stable(4, tries=6, gap=0.16)[0]:
        print("!! 读 A 期间状态变了，作废")
        return

    for want in (3, 2, 1):
        if not drop(act, want):
            print("!! 降点失败，停止")
            return
        time.sleep(CD_SUB)
        t0 = time.time()
        _a, v = read_segs(rd, segs)
        snap[want] = v
        print("   读 orbs=%d %.2fs" % (want, time.time() - t0))
        if not OA.orbs_stable(want, tries=6, gap=0.16)[0]:
            print("!! 读 orbs=%d 期间状态变了，作废" % want)
            return

    for name, view, step in (("int32", np.int32, 1), ("float32", np.float32, np.float32(1.0))):
        a = snap[4].view(np.float32) if view is np.float32 else snap[4]
        m = np.ones(len(a), bool)
        for want in (3, 2, 1):
            v = snap[want].view(np.float32) if view is np.float32 else snap[want]
            diff = v.astype(np.float64) - a.astype(np.float64)
            m &= np.abs(diff - step) < 1e-6
            a = v
        idx = np.where(m)[0]
        print("=== [%s] 逐级 +1 计数器候选 %d 个 ===" % (name, len(idx)))
        for i in idx[:24]:
            print("    0x%x  vals=%s" % (int(addrs[i]),
                                         [float(snap[w][i]) for w in (4, 3, 2, 1)]))
        # 反向（-1）
        a = snap[4].view(np.float32) if view is np.float32 else snap[4]
        m2 = np.ones(len(a), bool)
        for want in (3, 2, 1):
            v = snap[want].view(np.float32) if view is np.float32 else snap[want]
            diff = v.astype(np.float64) - a.astype(np.float64)
            m2 &= np.abs(diff + step) < 1e-6
            a = v
        idx2 = np.where(m2)[0]
        print("=== [%s] 逐级 -1 计数器候选 %d 个 ===" % (name, len(idx2)))
        for i in idx2[:12]:
            print("    0x%x  vals=%s" % (int(addrs[i]),
                                         [float(snap[w][i]) for w in (4, 3, 2, 1)]))
    act.close()


if __name__ == "__main__":
    main("arena" if "--arena" in sys.argv else "anon")
