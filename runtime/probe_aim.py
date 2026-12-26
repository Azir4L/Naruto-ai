"""probe_aim.py —— 验证「朝向」是否决定命中

A/B 实验：
  A) 先按「远离对手」的方向（背对），再放技能 → 期望 miss
  B) 先按「朝向对手」的方向（面对），再放技能 → 期望 hit

分别测量 hp_opp 掉血。若 A 明显小于 B，则朝向是必要条件，
示范数据必须先转身再出手。
"""
import argparse
import sys
import time
import os

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from nrtnet import ActClient
from nrt_obs import StateExtractor
from nrtvideo import VideoStream

N, NE, E, SE, S, SW, W, NW = range(8)
STILL = 8
ATTACK, SKILL1, SKILL2, SKILL3, SUB = 9, 10, 11, 12, 13


def dir_index(dx, dy):
    """(dx,dy) → 8 向索引（屏幕坐标系：x 右 +，y 下 +）"""
    import math
    ang = math.degrees(math.atan2(dy, dx))  # 0=E, 90=S(下), -90=N
    idx = int(round((ang + 360) % 360 / 45.0)) % 8
    return {0: E, 1: SE, 2: S, 3: SW, 4: W, 5: NW, 6: N, 7: NE}[idx]


class Probe:
    def __init__(self, fps=12):
        self.act = ActClient()
        self.vs = VideoStream(w=640, h=360, fps=fps, time_limit=300).start()
        self.ext = StateExtractor(640, 360)
        self.t_last = 0.0

    def frame(self, settle=0.0):
        if settle:
            time.sleep(settle)
        ts, fr = self.vs.next_frame()
        st = self.ext.state(fr)
        return st

    def hold_dir(self, d, secs):
        self.act.send("act1 %d" % d)
        time.sleep(secs)
        self.act.send("act1 %d" % STILL)
        time.sleep(0.08)

    def tap(self, a, settle=0.0):
        self.act.send("act1 %d" % a)
        if settle:
            time.sleep(settle)

    def close(self):
        try:
            self.act.send("act1 %d" % STILL)
        except Exception:
            pass
        self.vs.close()
        self.act.close()


def approach_until(pr, want_dist, max_secs=4.0):
    """朝对手走近到 want_dist 以内"""
    t0 = time.time()
    while time.time() - t0 < max_secs:
        st = pr.frame()
        sp, op, dist = st["self_pos"], st["opp_pos"], st["dist"]
        if sp is None or op is None:
            return st
        if dist is not None and dist <= want_dist:
            return st
        d = dir_index(op[0] - sp[0], op[1] - sp[1])
        pr.act.send("act1 %d" % d)
        time.sleep(0.12)
    pr.act.send("act1 %d" % STILL)
    return pr.frame()


def trial(pr, face_toward, skill, n_rep=2):
    """face_toward=True 时先转身面向对手再出手"""
    st = approach_until(pr, 0.24)
    sp, op = st["self_pos"], st["opp_pos"]
    if sp is None or op is None:
        return None
    hp0 = st["hp_opp"]

    fwd = dir_index(op[0] - sp[0], op[1] - sp[1])
    back = {N: S, S: N, E: W, W: E, NE: SW, SW: NE, NW: SE, SE: NW}[fwd]
    pr.hold_dir(fwd if face_toward else back, 0.18)

    for _ in range(n_rep):
        pr.tap(skill, settle=0.55)
    time.sleep(0.5)

    st2 = pr.frame()
    hp1 = st2["hp_opp"]
    dmg = (hp0 or 0) - (hp1 or 0)
    return dict(dist_before=st["dist"], hp0=hp0, hp1=hp1, dmg=round(dmg, 4),
                face_toward=face_toward, skill=skill)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--skill", type=int, default=SKILL1)
    ap.add_argument("--rounds", type=int, default=3)
    args = ap.parse_args()

    pr = Probe()
    out = []
    try:
        for r in range(args.rounds):
            a = trial(pr, False, args.skill)   # 背对
            print("A 背对:", a)
            out.append(a)
            time.sleep(0.6)
            b = trial(pr, True, args.skill)    # 面对
            print("B 面对:", b)
            out.append(b)
            time.sleep(0.6)
    finally:
        pr.close()

    A = [x["dmg"] for x in out if x and not x["face_toward"]]
    B = [x["dmg"] for x in out if x and x["face_toward"]]
    print()
    print("背对 平均伤害 %.4f  命中 %d/%d" % (np.mean(A) if A else 0,
                                          sum(1 for x in A if x > 0.01), len(A)))
    print("面对 平均伤害 %.4f  命中 %d/%d" % (np.mean(B) if B else 0,
                                          sum(1 for x in B if x > 0.01), len(B)))


if __name__ == "__main__":
    main()
