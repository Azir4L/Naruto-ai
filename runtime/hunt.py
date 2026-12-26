"""
hunt.py —— 用「掉血反馈」搜索敌人，不依赖对手坐标。

为什么需要它
------------
`nrt_ring.py` 只能在我们看得见对手时给出方向。实测 `aim2.png`
（训练场里对手在视野外）时，环检测把地面上的橙色光球当成了对手，
`dist` 报 0.10 其实对手根本不在屏幕里，于是「贴脸连按 14 次普攻
delta=0.0000」。盲扫内存（nrtunity `--scan --all`）一次吐出 5.5 万
个 Transform 候选，全是场景装饰，也没法用。

所以改用**闭环搜索**：往一个方向走一小段 → 连按普攻 → 看对手血条
是否掉了。掉了说明这个方向有敌人，继续压；没掉就转 45°。这是在
「伤害」这个可测量目标上做爬山，完全不需要知道对手在哪。

用法
----
    py hunt.py                # 默认 60 秒
    py hunt.py --seconds 120
    py hunt.py --probe        # 只打印状态，不下发动作
"""
from __future__ import annotations

import argparse
import colorsys
import csv
import math
import os
import sys
import time

import numpy as np

try:
    from . import nrt_actions as A
    from .nrt_obs import StateExtractor
    from .nrtnet import ActClient
    from .nrtvideo import VideoStream
except ImportError:
    import nrt_actions as A
    from nrt_obs import StateExtractor, numeric32
    from nrtnet import ActClient
    from nrtvideo import VideoStream

STILL = A.STILL
ATTACK = A.ATTACK
SKILL1, SKILL2, SKILL3 = A.SKILL1, A.SKILL2, A.SKILL3

# 每个方向走多久。太短走不动（角色有加速度），太长会冲过头。
STEP_SECS = 0.55
# 一个方向上打几次，用来判定「这里有没有人」
SWING = 3
# 判定命中的血量阈值。血条宽度约 470px，一次普攻掉 1~3%，
# 用 0.004 可以滤掉血条抖动但接住真实伤害。
HIT_EPS = 0.004


def log(msg):
    print(msg, flush=True)


def resize90x160(fr):
    """把任意分辨率画面缩到训练用的 160x90。与 agent.py 保持同一实现。"""
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(fr).resize((160, 90), Image.BILINEAR),
                          dtype=np.uint8)
    except Exception:
        h, w = fr.shape[:2]
        ys = (np.arange(90) * h // 90).astype(np.int32)
        xs = (np.arange(160) * w // 160).astype(np.int32)
        return np.ascontiguousarray(fr[ys][:, xs], dtype=np.uint8)


def burst(act, grab, state, hp_before, push=None):
    """
    命中后的一整套输出：普攻连段 → 一技能 → 一技能划普攻 → 二技能。

    为什么不是简单的「多按几次普攻」：对手（训练场木桩）会缓慢回血，
    单次普攻只掉 0.004 左右，光靠普攻永远压不下去。实测 `hunt.csv`
    里 35 步只掉 0.0216。这里把技能也压进去，靠技能的高伤害把血量
    真正打下来 —— 同时这也是训练数据里最需要的那种「有效连招」样本。
    """
    h0 = hp_before
    for a, wait in ((ATTACK, 0.16), (ATTACK, 0.16), (ATTACK, 0.18),
                    (SKILL1, 0.30),
                    (A.FIRST_COMBO + 0, 0.45),      # 一技能划普攻
                    (SKILL2, 0.35),
                    (A.SUMMON, 0.40),               # 通灵压场
                    (A.SCROLL, 0.30),               # 密卷增益
                    (ATTACK, 0.18), (ATTACK, 0.18)):
        (push or (lambda x: act.send("act1 %d" % x)))(a)
        time.sleep(wait)
    (push or (lambda x: act.send("act1 %d" % x)))(STILL)
    time.sleep(0.15)
    return max(0.0, h0 - state(grab())["hp_opp"])


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60.0)
    ap.add_argument("--video-size", default="1280x720")
    ap.add_argument("--video-fps", type=int, default=15)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--csv", default="../.cap/hunt.csv")
    ap.add_argument("--record", default="", help="存示范数据 npz（帧+32维数值+动作）")
    ap.add_argument("--record-every", type=int, default=1)
    args = ap.parse_args()

    w, h = (int(x) for x in args.video_size.lower().split("x"))
    ext = StateExtractor(w, h)
    act = ActClient()
    cap = VideoStream(w=w, h=h, fps=args.video_fps).start()

    def grab():
        return cap.next_frame()[1]

    def state(fr):
        return ext.state(fr)

    rec_frames, rec_actions, rec_numeric = [], [], []
    last = {"fr": None, "num": None}

    def snap(action):
        """记录「此刻看到的画面 + 数值 + 正在做的动作」。"""
        if not args.record:
            return
        fr = grab()
        st2 = ext.state(fr)
        rec_frames.append(resize90x160(fr))
        rec_numeric.append(numeric32(st2))
        rec_actions.append(int(action))

    def push(action):
        """下发动作，并在同一帧上下文里记一条示范。"""
        snap(action)
        act.send("act1 %d" % action)

    try:
        st = state(grab())
        hp0 = st["hp_opp"]
        log("hp_opp=%.4f hp_self=%.4f chakra=%.3f" % (hp0, st["hp_self"], st["chakra_self"]))
        if args.probe:
            return 0

        rows = []
        d = A.MOVE_NAMES.index("E")  # 起始朝向：向右
        t0 = time.time()
        best = hp0
        hits = 0
        step = 0

        while time.time() - t0 < args.seconds:
            step += 1
            # 1) 朝 d 走一小段
            push(d)
            time.sleep(STEP_SECS)
            push(STILL)
            time.sleep(0.06)

            # 2) 连打，逐帧看血
            before = state(grab())["hp_opp"]
            got = 0.0
            for _ in range(SWING):
                push(ATTACK)
                time.sleep(0.20)
                now_hp = state(grab())["hp_opp"]
                if before - now_hp > 0:
                    got = max(got, before - now_hp)
                    before = now_hp

            hit = got >= HIT_EPS
            if hit:
                hits += 1
                # 3) 命中就地打满一套：普攻连段 + 技能 + 连招。
                #    对手是木桩会回血，必须在这几秒里把伤害打够，
                #    走开再回来攒的那点伤害会被回血吃掉。
                burst_dmg = burst(act, grab, state, before, push)
                got += burst_dmg
                after = state(grab())["hp_opp"]
                best = min(best, after)
                rows.append((round(time.time() - t0, 2), d, round(got, 4), round(after, 4), 1))
                log("t=%5.1f d=%d dmg=%.4f+%.4f hp_opp=%.4f BURST"
                    % (time.time() - t0, d, got - burst_dmg, burst_dmg, after))
            else:
                after = before
                rows.append((round(time.time() - t0, 2), d, round(got, 4), round(after, 4), 0))
                log("t=%5.1f d=%d dmg=%.4f hp_opp=%.4f miss"
                    % (time.time() - t0, d, got, after))

            if after <= 0.02:
                log("对手已被击倒，停止")
                break

            # 没打到就转 45°；打到了换个方向绕，避免一直贴同一侧
            if not hit:
                d = (d + 1) % 8

        act.send("act1 %d" % STILL)
        log("--- summary ---")
        log("steps=%d hits=%d  start=%.4f best=%.4f drop=%.4f"
            % (step, hits, hp0, best, hp0 - best))

        if args.record and rec_frames:
            import numpy as np_
            os.makedirs(os.path.dirname(os.path.abspath(args.record)), exist_ok=True)
            np_.savez_compressed(
                args.record,
                frames=np_.stack(rec_frames).astype(np_.uint8),
                actions=np_.array(rec_actions, dtype=np_.int64),
                numeric=np_.stack(rec_numeric).astype(np_.float32),
            )
            log("recorded %d frames -> %s" % (len(rec_frames), args.record))

        if args.csv:
            os.makedirs(os.path.dirname(os.path.abspath(args.csv)), exist_ok=True)
            with open(args.csv, "w", newline="", encoding="utf-8") as f:
                wr = csv.writer(f)
                wr.writerow(["t", "dir", "dmg", "hp_opp", "hit"])
                wr.writerows(rows)
            log("csv -> %s" % args.csv)
        return 0
    finally:
        try:
            act.send("act1 %d" % STILL)
        except Exception:
            pass
        act.close()
        cap.close()


if __name__ == "__main__":
    sys.exit(main())
