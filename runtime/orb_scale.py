"""奥义点内存定位：尺度无关扫描（v19）

背景（必读，别重走）：
  前 18 条路线全部按「值 == 奥义点整数 0..4」去找，全部失败。
  `orb_arena.py --wide` 唯一存活的 0x7da69ceb8108 经阶梯测试证明是
  「基准 3 + 单次命中标志」，不是计数器。

关键怀疑（本脚本要验证的）：
  奥义点可能不是以 0..4 的整数存，而是**缩放表示**（例如 4 点 = 1000 / 800 / 250 单位，
  或 float 1.0/0.75/0.5/0.25），任何 `value ∈ [0,4]` 的约束都会把它过滤掉。

判据（尺度无关）：
  取 4 个真实状态 orbs = 4,3,2,1，要求同一槽位满足
      v[orb] ≈ v[4] * orb / 4
  容差 max(0.5, 1% * v[4])。这样 int 4/3/2/1、1000/750/500/250、1.0/0.75/0.5/0.25 都能命中。

三重硬约束（沿用 m11943 的要求）：
  1. 每一级都必须视觉确认（连续两次读数一致）才快照；
  2. 事件不成立就立刻放弃本轮，不做任何推断；
  3. 快照前后各确认一次，只有前后都等于同一值才算同一状态。
"""
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import orb_arena as OA
import panel as P
import relaunch as R
import nrtnet

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "orb_scale.json")

CD_SUB = 5.2
CONFIRM_TRIES = 16
CONFIRM_GAP = 0.16


def orbs_stable(expect, tries=CONFIRM_TRIES, gap=CONFIRM_GAP):
    """连续两次读数都等于 expect 才返回 True（包一层 OA 的三元组返回值）。"""
    ok, n, det = OA.orbs_stable(expect, tries=tries, gap=gap)
    return ok


def seg_arr(rd, lo, ln):
    d, bad = rd.read_block(lo, ln)
    n = (len(d) // 4) * 4
    if bad:
        print("   [warn] 读段有 %d 块失败" % bad)
    return np.frombuffer(d[:n], np.int32).copy()


def sub_once(act, cd=CD_SUB):
    """开敌人攻击 → 刷替身直到视觉下降 → 关敌人攻击。"""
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
    time.sleep(0.45)
    return got


def capture(levels=4, cycles=1):
    """抓 orbs = 4,3,2,1 的四份 arena 段快照。"""
    rd = S.reader()
    act = nrtnet.ActClient()
    pid, lo, ln = OA.arena()
    print("arena 段 0x%x len %.1f MB" % (lo, ln / 1048576.0))

    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    snaps = []
    for cyc in range(cycles):
        R.tap(*P.HUD_RESET, wait=1.8)
        if not orbs_stable(4):
            print("!! 复位后不是 4 点，放弃本轮")
            return snaps
        for lv in range(levels):
            want = 4 - lv
            if lv > 0:
                if not sub_once(act):
                    print("!! 替身没生效（停在 %d）" % F.state()["orbs"])
                    break
                time.sleep(CD_SUB)
            if not orbs_stable(want):
                print("!! 视觉未达 %d 点，停止" % want)
                break
            t0 = time.time()
            arr = seg_arr(rd, lo, ln)
            dt = time.time() - t0
            # 读完之后再确认一次：前后同值才算同一状态
            if not orbs_stable(want, tries=6):
                print("!! 读完状态漂移（%d），丢弃这一级" % want)
                break
            print("   [level %d] orbs=%d 读 %.2fs 槽 %d" % (lv, want, dt, len(arr)))
            snaps.append({"orbs": want, "arr": arr, "lo": lo})
    act.close()
    return snaps


def analyze(snaps, top=20):
    if len(snaps) < 4:
        print("快照不足 4 级（%d），无法做尺度判定" % len(snaps))
        return []
    snaps = sorted(snaps, key=lambda s: -s["orbs"])
    v4 = snaps[0]["arr"].astype(np.float64)
    n = min(len(s["arr"]) for s in snaps)
    v4 = v4[:n]
    base_lo = snaps[0]["lo"]

    mask = (v4 > 0) & (v4 < 1e9)
    for s in snaps[1:]:
        k = s["orbs"]
        vk = s["arr"][:n].astype(np.float64)
        pred = v4 * (float(k) / 4.0)
        tol = np.maximum(0.5, 0.01 * np.abs(v4))
        mask &= np.abs(vk - pred) <= tol
        if mask.sum() == 0:
            print("   [级 %d] 已无候选" % k)
            break

    idx = np.where(mask)[0]
    print("=== 尺度无关候选 %d 个 ===" % len(idx))
    out = []
    for i in idx[:top]:
        vals = [int(s["arr"][i]) for s in snaps]
        out.append({"addr": "0x%x" % (base_lo + int(i) * 4), "vals": vals})
        print("   %s  %s" % (out[-1]["addr"], vals))

    # 再按 float32 视点扫一遍
    print("=== float32 视点 ===")
    f4 = snaps[0]["arr"][:n].view(np.float32).astype(np.float64)
    fmask = (f4 > 0) & (f4 <= 1.5)
    for s in snaps[1:]:
        k = s["orbs"]
        fk = s["arr"][:n].view(np.float32).astype(np.float64)
        pred = f4 * (float(k) / 4.0)
        fmask &= np.abs(fk - pred) <= np.maximum(0.005, 0.01 * np.abs(f4))
    fidx = np.where(fmask)[0]
    print("   float 候选 %d 个" % len(fidx))
    for i in fidx[:top]:
        vals = [float(s["arr"][i:round(i) + 1].view(np.float32)[0]) for s in snaps]
        a = "0x%x" % (base_lo + int(i) * 4)
        out.append({"addr": a, "vals": vals, "type": "f32"})
        print("   %s  %s" % (a, ["%.6f" % v for v in vals]))

    return out


def main():
    import sys

    cycles = 1
    for i, a in enumerate(sys.argv):
        if a == "--cycles" and i + 1 < len(sys.argv):
            cycles = int(sys.argv[i + 1])
    snaps = capture(levels=4, cycles=cycles)
    res = analyze(snaps)
    if res:
        json.dump(res, open(OUT, "w"), indent=1)
        print("已写入 %s" % OUT)
    else:
        print("无候选")


if __name__ == "__main__":
    main()
