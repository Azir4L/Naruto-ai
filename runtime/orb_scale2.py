"""奥义点内存定位：快照落盘 + 多假设离线判定（v20）

动机
  19 条在线路线全部失败，且每次失败都要重跑一遍游戏操作（约 1 分钟/轮），
  无法对同一批快照尝试不同判据。本脚本把「orbs = 4,3,2,1」四级快照存成 npz，
  之后所有假设都在本地 numpy 里试，不再碰游戏。

已证伪的假设（别重走）
  - value == orbs 的 int32（arena 段，精确 4→3 后剩 0）
  - Lua TValue 签名 `v==k && next==0`
  - float32 归一化 1.0/0.75/0.5/0.25
  - fighter 表 ±0x1000 / ±0x2000 / ±0x8000 差分
  - 全 rw 段（>40s 必崩游戏）

本脚本试的假设
  H1 线性缩放：v[orb] ≈ v[4] * orb / 4，相对容差 2%（不是绝对 0.5，
     所以 [1,1,1,0] 这种布尔不会再混进来）
  H2 位掩码：4 位里亮 orb 个，值形如 0b1111→0b0111→0b0011→0b0001
     （即 15→7→3→1、30→14→6→2、60→28→12→4…）
  H3 单调递减且四级全不同（不含绝对值，纯序关系）
  H4 float 线性缩放（相对容差 2%）
"""
import json
import os
import sys
import time

import numpy as np

import fastshot as F
import nrt_state as S
import orb_arena as OA
import panel as P
import relaunch as R
import nrtnet

HERE = os.path.dirname(os.path.abspath(__file__))
NPZ = os.path.join(HERE, "..", "models", "orb_scale.npz")
OUT = os.path.join(HERE, "..", "models", "orb_scale.json")
CD_SUB = 5.2


def capture(levels=4):
    rd = S.reader()
    act = nrtnet.ActClient()
    pid, lo, ln = OA.arena()
    print("[arena] pid=%s 段 0x%x len %.1f MB 槽 %d"
          % (pid, lo, ln / 1048576.0, ln // 4))

    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.HUD_RESET, wait=1.8)

    arrs, orbs = [], []
    for lv in range(levels):
        want = 4 - lv
        if lv > 0:
            P.set_switch(P.SW_ENEMY_ATK, True)
            R.tap(*P.CLOSE)
            time.sleep(0.3)
            before = F.state()["orbs"]
            t0 = time.time()
            while time.time() - t0 < 6.0:
                act.send("tap 4")
                time.sleep(0.08)
                if F.state()["orbs"] < before:
                    break
            P.set_switch(P.SW_ENEMY_ATK, False)
            R.tap(*P.CLOSE)
            time.sleep(0.5 + CD_SUB)
        ok, n, det = OA.orbs_stable(want)
        if not ok:
            print("!! 视觉未达 %d 点（实际 %d %s），停止" % (want, n, OA.fmt(det)))
            break
        t0 = time.time()
        d, bad = rd.read_block(lo, ln)
        n4 = (len(d) // 4) * 4
        arr = np.frombuffer(d[:n4], np.int32).copy()
        dt = time.time() - t0
        ok2, n2, _ = OA.orbs_stable(want, tries=6)
        if not ok2:
            print("!! 读完漂移（%d），丢弃本级" % n2)
            break
        print("   [level %d] orbs=%d 读 %.2fs bad=%s 槽 %d" % (lv, want, dt, bad, len(arr)))
        arrs.append(arr)
        orbs.append(want)

    act.close()
    if len(arrs) >= 2:
        n = min(len(a) for a in arrs)
        stack = np.stack([a[:n] for a in arrs])
        np.savez_compressed(NPZ, arrs=stack, orbs=np.array(orbs), lo=np.array([lo]))
        print("[saved] %s  levels=%s  槽 %d" % (NPZ, orbs, n))
    return len(arrs)


def load():
    z = np.load(NPZ)
    return z["arrs"], [int(x) for x in z["orbs"]], int(z["lo"][0])


def h_linear(arrs, orbs, lo, rel=0.02, typ="i32"):
    """H1/H4：v[orb] ≈ v[4] * orb/4，相对容差 rel。"""
    order = np.argsort([-o for o in orbs])
    a4 = arrs[order[0]]
    if typ == "f32":
        v4 = a4.view(np.float32).astype(np.float64)
        # 排除 denormal（打印成 0.000000 但 >0，会污染 mask）：容量至少 0.5
        ok0 = np.isfinite(v4) & (v4 >= 0.5) & (v4 <= 1e6)
    else:
        v4 = a4.astype(np.float64)
        ok0 = v4 > 0
    mask = ok0.copy()
    for k in order[1:]:
        o = orbs[k]
        ak = arrs[k]
        vk = (ak.view(np.float32) if typ == "f32" else ak).astype(np.float64)
        pred = v4 * (float(o) / float(orbs[order[0]]))
        tol = np.maximum(np.abs(v4) * rel, 0.01)
        mask &= np.abs(vk - pred) <= tol
        mask &= np.isfinite(vk)
        if not mask.any():
            print("   [%s/level %d] 已无候选" % (typ, o))
            return []
        print("   [%s/level %d] 剩 %d" % (typ, o, int(mask.sum())))
    idx = np.where(mask)[0]
    print("   %s 线性候选 %d 个" % (typ, len(idx)))
    out = []
    for i in idx[:24]:
        vals = [(float(arrs[k][i:i + 1].view(np.float32)[0]) if typ == "f32"
                 else int(arrs[k][i])) for k in order]
        rec = {"addr": "0x%x" % (lo + int(i) * 4), "type": typ, "vals": vals,
               "orbs": [orbs[k] for k in order]}
        out.append(rec)
        print("      %s  %s" % (rec["addr"], ["%.6f" % v for v in vals] if typ == "f32" else vals))
    return out


def h_bitmask(arrs, orbs, lo):
    """H2：4 位里亮 orb 个。允许左/右对齐与任意缩放因子 1,2,4,8...。"""
    order = np.argsort([-o for o in orbs])
    a4 = arrs[order[0]].astype(np.int64)
    mask = a4 > 0
    for k in order[1:]:
        o, ak = orbs[k], arrs[k].astype(np.int64)
        # 由 a4 的 popcount 反推：要求 popcount(a4) - popcount(ak) == 4 - o
        pc4 = np.zeros_like(a4)
        pc = np.zeros_like(ak)
        for b in range(32):
            pc4 += (a4 >> b) & 1
            pc += (ak >> b) & 1
        mask &= (pc4 - pc) == (orbs[order[0]] - o)
        mask &= (a4 & ak) == ak   # 缩小只能是关位，不能换位
        if not mask.any():
            print("   bitmask：level %d 已无候选" % o)
            return []
    idx = np.where(mask)[0]
    print("   bitmask 候选 %d 个" % len(idx))
    out = []
    for i in idx[:24]:
        vals = [int(arrs[k][i]) for k in order]
        rec = {"addr": "0x%x" % (lo + int(i) * 4), "type": "mask", "vals": vals,
               "orbs": [orbs[k] for k in order]}
        out.append(rec)
        print("      %s  %s  =  %s" % (rec["addr"], vals, [bin(v & 0xF) for v in vals]))
    return out


def h_monotone(arrs, orbs, lo, typ="i32"):
    """H3：四级严格单调递减（纯序关系，不看绝对值）。"""
    order = np.argsort([-o for o in orbs])
    sig = [arrs[k] for k in order]
    mask = np.ones(sig[0].shape, bool)
    for i in range(len(sig) - 1):
        if typ == "f32":
            a = sig[i].view(np.float32)
            b = sig[i + 1].view(np.float32)
            mask &= np.isfinite(a) & np.isfinite(b) & (a > b) & (np.abs(a) < 1e6)
        else:
            mask &= sig[i] > sig[i + 1]
    idx = np.where(mask)[0]
    print("   %s 单调递减+全不同 候选 %d 个" % (typ, len(idx)))
    out = []
    for i in idx[:24]:
        vals = [(float(sig[k][i:i + 1].view(np.float32)[0]) if typ == "f32"
                 else int(sig[k][i])) for k in range(len(sig))]
        rec = {"addr": "0x%x" % (lo + int(i) * 4), "type": "mono-" + typ, "vals": vals}
        out.append(rec)
        print("      %s  %s" % (rec["addr"], vals))
    return out


def analyze():
    arrs, orbs, lo = load()
    print("=== 已载入 levels=%s 槽 %d lo=0x%x ===" % (orbs, arrs.shape[1], lo))
    res = []
    print("-- H1 int32 线性缩放 --")
    res += h_linear(arrs, orbs, lo, rel=0.02, typ="i32")
    print("-- H4 float32 线性缩放 --")
    res += h_linear(arrs, orbs, lo, rel=0.02, typ="f32")
    print("-- H2 位掩码 --")
    res += h_bitmask(arrs, orbs, lo)
    print("-- H3 int32 严格单调递减 --")
    res += h_monotone(arrs, orbs, lo, "i32")
    print("-- H3 float32 严格单调递减 --")
    res += h_monotone(arrs, orbs, lo, "f32")
    if res:
        json.dump(res, open(OUT, "w"), indent=1)
        print("已写入 %s（%d 条）" % (OUT, len(res)))
    else:
        print("全部假设均为 0 候选")
    return res


if __name__ == "__main__":
    if "--capture" in sys.argv:
        capture(4)
    analyze()
