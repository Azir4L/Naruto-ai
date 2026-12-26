#!/usr/bin/env python
"""
bot_rule.py —— 基于规则的战斗机器人（示范数据的主要来源）

它不是最终方案，而是**教师**：先用规则打出「像样」的行为，
把 (画面, 状态, 动作) 录下来当行为克隆的训练集，
神经网络学会后再替代规则。

  py bot_rule.py --seconds 120                     # 规则策略
  py bot_rule.py --seconds 120 --seq               # 固定脚本（覆盖全动作）
  py bot_rule.py --seconds 120 --record ../train/data/demos/x.npz

走 TCP 长连接（nrtnet），实测 6.2~6.5 fps。

动作空间 20 维（定义在 nrt_actions.py，与设备侧 nrtact 严格一致）：
  0..7 摇杆 8 向 / 8 静止 / 9..14 单键 / 15..19 「划」式连招

两类动作的下发语义完全不同：
  · 摇杆 是**持续性**的：按住即持续移动，只在与上次不同时才下发
  · 单键 是**瞬时**的：每次按下都是独立事件，按本地冷却 debounce
  · 连招 是**序列**：设备侧自己会做「点A → 120ms → 点B」，
    策略层只需发一个索引，但**起手技在冷却时整条连招不可用**
"""
import argparse
import json
import os
import sys
import time

import math

import numpy as np

try:
    from .nrt_ring import aim_dir
except ImportError:
    from nrt_ring import aim_dir

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient, CapClient
from nrt_obs import StateExtractor, numeric32
from nrt_actions import (NUM_ACTIONS, ACTION_NAMES, STILL, ATTACK, SKILL1,
                         SKILL2, SKILL3, SUB, FIRST_COMBO, COMBO_DEPENDS,
                         CD, is_move, is_combo, name_of)

N, NE, E, SE, S, SW, W, NW = range(8)


class Kiter:
    """
    相位机：把「贴脸站桩平A」变成「进-打-退-再进」的循环。

    练习场里对手是不动的木桩，血条不掉、距离恒定，规则机器人会一直
    停在 attack 分支，录出来的示范 90% 都是普攻。真正的玩家打完一套
    会拉开距离。
    """

    def __init__(self, engage_secs=2.2, retreat_secs=1.4):
        self.engage = engage_secs
        self.retreat = retreat_secs
        self.phase = "APPROACH"
        self.until = 0.0

    def step(self, now, dist):
        if self.phase == "APPROACH":
            if dist is not None and dist <= 0.22:
                self.phase = "ENGAGE"
                self.until = now + self.engage
        elif self.phase == "ENGAGE":
            if now >= self.until:
                self.phase = "RETREAT"
                self.until = now + self.retreat
        else:
            if now >= self.until:
                self.phase = "APPROACH"
        return self.phase


class Seq:
    """
    固定时序脚本 —— 为示范数据服务，不是策略。

    覆盖全部 20 个动作，保证每个动作都有足够样本，模型至少能学会
    「这个按钮按下去长什么样」。一轮约 9.5 秒。
    """

    PLAN = [
        (0.50, E, "seq-E"),
        (0.40, NE, "seq-NE"),
        (0.50, W, "seq-W"),
        (0.40, NW, "seq-NW"),
        (0.22, ATTACK, "seq-attack"),
        (0.22, ATTACK, "seq-attack"),
        (0.30, SKILL1, "seq-skill1"),
        (0.45, N, "seq-N"),
        (0.40, S, "seq-S"),
        (0.30, SKILL2, "seq-skill2"),
        (0.35, SKILL3, "seq-skill3"),
        (0.45, STILL, "seq-still"),
        (0.35, SUB, "seq-sub"),
        (0.30, SE, "seq-SE"),
        (0.30, SW, "seq-SW"),
        # 五个「划」式连招 —— 每个之间留足前摇+后摇，避免互相打断
        (0.60, 15, "seq-c1a"),
        (0.60, 16, "seq-c1c3"),
        (0.60, 17, "seq-c2a"),
        (0.60, 18, "seq-c2c3"),
        (0.60, 19, "seq-c3a"),
    ]

    def __init__(self):
        self.i = 0
        self.until = 0.0
        self.cycle = 0
        self._cur = self.PLAN[0]
        self.key = (-1, -1)

    def pick(self, now):
        if now >= self.until:
            ent = self.PLAN[self.i]
            self.until = now + ent[0]
            self.i += 1
            if self.i >= len(self.PLAN):
                self.i = 0
                self.cycle += 1
            self._cur = ent
            self.key = (self.cycle, self.i)
        return self._cur[1], self._cur[2]


def decide(st, cd_until, now, hist, kiter=None, loc=None):
    """
    规则策略，返回 (动作索引, 理由)。

    ## 瞄准（用户 m03193「技能命中敌人才能造成伤害，你都没瞄准呀」）
    旧版只有 E/W 两个方向（`toward = E if op[0] > sp[0] else W`），而战斗是 2D 平面，
    对手经常在我方上/下方，横着走永远贴不上。现在改成 **8 向**：
    用 `nrt_ring.aim_dir(loc)` 把「对手相对我方的屏幕位移」映射成 MOVE_NAMES 的索引，
    再按需要选「朝对手」或「背对手」两套方向。
    `loc` 是 `nrt_ring.locate()` 的结果（含 self_pos/opp_pos/dist）；不传就用 st 里的字段。

    ## 命中前提（`probe_cd_approach.py` 实测）
    屏幕归一化距离 `dist < 0.30` 才能稳定命中，`> 0.50` 基本全 miss。
    所以阈值：CLOSE=0.16（贴身连招）、MID=0.30（常规技能）、FAR=0.45（只有远程技）。
    """
    hp_self = st.get("hp_self")
    hp_opp = st.get("hp_opp")
    if hp_opp is None:
        return ATTACK, "no-hp"
    if hp_opp <= 0.03:
        return STILL, "win"

    sp, op, dist = st.get("self_pos"), st.get("opp_pos"), st.get("dist")

    # 对手不在画面里：**扫描式搜敌**，不要死按 E。
    # 之前 3597/3793 帧都是 `no-target-advance` 死按 E，结果角色一路走到墙角、
    # 镜头里永远没有对手。现在按时间轮换 8 个方向，1.2 秒换一个，
    # 保证两圈（约 10 秒）内一定把整个场地扫一遍。
    if sp is None or op is None or dist is None:
        sweep = int(now / 1.2) % 8
        return sweep, "search"

    fwd = aim_dir(loc) if loc else None
    if fwd is None and sp and op:
        # st 里没有 loc 时，就地算一次方向
        dx = op[0] - sp[0]
        dy = op[1] - sp[1]
        if abs(dx) < 0.02 and abs(dy) < 0.02:
            fwd = None
        else:
            ang = math.degrees(math.atan2(-dy, dx))
            fwd = int(round((90.0 - ang) / 45.0)) % 8
    toward = fwd if fwd is not None else E
    # 背向 = 反 180°
    away = (toward + 4) % 8

    CLOSE, MID, FAR = 0.16, 0.30, 0.45

    def ready(idx):
        return now >= cd_until.get(idx, 0)

    def combo_ok(idx):
        """连招可用 = 自身不在冷却 且 起手技不在冷却"""
        if not ready(idx):
            return False
        dep = COMBO_DEPENDS.get(idx)
        if dep is not None and not ready(dep):
            return False
        return True

    if hp_self is not None and hp_self < 0.30:
        if ready(SUB):
            return SUB, "lowhp-sub"
        return away, "lowhp-retreat"

    phase = kiter.step(now, dist) if kiter is not None else "ENGAGE"

    if phase == "RETREAT":
        if combo_ok(17) and dist <= FAR:
            return 17, "retreat-c2a"
        return away, "retreat"

    if phase == "APPROACH" and dist > CLOSE:
        if combo_ok(15) and dist <= FAR:
            return 15, "approach-c1a"
        if ready(SKILL2) and dist <= FAR:
            return SKILL2, "approach-skill2"
        return toward, "approach"

    # ---- ENGAGE ----
    if combo_ok(16) and dist <= CLOSE:
        return 16, "engage-c1c3"
    if combo_ok(19) and dist <= MID:
        return 19, "engage-c3a"
    if combo_ok(18) and dist <= MID:
        return 18, "engage-c2c3"
    if combo_ok(17) and dist <= MID:
        return 17, "engage-c2a"

    if ready(SKILL3) and dist <= MID:
        return SKILL3, "skill3"
    if ready(SKILL1) and dist <= FAR:
        return SKILL1, "skill1"
    if ready(SKILL2) and dist <= FAR:
        return SKILL2, "skill2"
    if dist > MID:
        return toward, "approach"
    if dist > CLOSE:
        return toward, "close-in"

    return ATTACK, "attack"


def resize90x160(fr):
    """帧 → 160x90 训练分辨率（有 PIL 用 PIL，否则 numpy 步进）"""
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(fr).resize((160, 90), Image.BILINEAR),
                          dtype=np.uint8)
    except Exception:
        h, w = fr.shape[:2]
        ys = (np.arange(90) * h // 90).astype(np.int32)
        xs = (np.arange(160) * w // 160).astype(np.int32)
        return np.ascontiguousarray(fr[ys][:, xs], dtype=np.uint8)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--record", default="", help="保存 npz 路径")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--act-port", type=int, default=9701)
    ap.add_argument("--cap-port", type=int, default=9702)
    ap.add_argument("--video", action="store_true",
                    help="用 screenrecord+ffmpeg 视频流（~30fps）替代 nrtcap（~3fps）")
    ap.add_argument("--video-fps", type=int, default=12)
    ap.add_argument("--video-size", default="1280x720",
                    help="采集分辨率 WxH。默认 1280x720：640x360 下脚下光环的"
                         "青色环只有约 400 像素，颜色掩码经常漏检"
                         "（实测 640x360 命中 8/12，1280x720 命中 12/12）")
    ap.add_argument("--engage", type=float, default=2.2, help="贴脸输出持续秒数")
    ap.add_argument("--retreat", type=float, default=1.4, help="拉开距离持续秒数")
    ap.add_argument("--seq", action="store_true",
                    help="用固定脚本代替规则（录示范数据用，行为分布更均衡）")
    args = ap.parse_args()

    act = ActClient(port=args.act_port)
    if args.video:
        from nrtvideo import VideoStream
        try:
            w, h = (int(x) for x in args.video_size.lower().split("x"))
        except Exception:
            w, h = 1280, 720
        cap = VideoStream(w=w, h=h, fps=args.video_fps,
                          time_limit=int(args.seconds) + 30).start()
        print(f"video stream {w}x{h}@{args.video_fps}  actions={NUM_ACTIONS}")
    else:
        cap = CapClient(port=args.cap_port)
        w, h, _ = cap.read_header()
        print(f"stream {w}x{h}  actions={NUM_ACTIONS}")
    ext = StateExtractor(w, h)

    rec = {"frames": [], "actions": [], "numeric": []} if args.record else None
    hist = []
    prev_move = STILL
    prev_key = None
    cd_until = {}
    counts = {}
    n = 0
    t0 = time.time()
    kiter = Kiter(engage_secs=args.engage, retreat_secs=args.retreat)
    seq = Seq() if args.seq else None

    if seq is not None:
        print(f"mode: seq ({len(Seq.PLAN)} 条目，覆盖全部 {NUM_ACTIONS} 个动作)")
    else:
        print(f"mode: rule (kiter {args.engage}s/{args.retreat}s)")

    print(f"bot running {args.seconds}s  dry_run={args.dry_run}")
    try:
        while time.time() - t0 < args.seconds:
            ts, fr = cap.next_frame()
            now = time.time()

            st = ext.state(fr)
            num = numeric32(st)

            if seq is not None:
                a, why = seq.pick(now)
                key = seq.key
                if key != prev_key:
                    if not args.dry_run:
                        act.send("act1 %d" % a)
                    prev_key = key
                    hist.append(a)
            else:
                loc = ext.locate(fr)
                a, why = decide(st, cd_until, now, hist, kiter, loc=loc)
                if is_move(a):
                    # 摇杆：持续动作，只在变化时下发
                    if a != prev_move:
                        if not args.dry_run:
                            act.send("act1 %d" % a)
                        prev_move = a
                else:
                    # 单键 / 连招：瞬时动作，本地冷却 debounce
                    if now >= cd_until.get(a, 0):
                        if not args.dry_run:
                            act.send("act1 %d" % a)
                        cd_until[a] = now + CD.get(a, 0.3)
                        hist.append(a)

            counts[why] = counts.get(why, 0) + 1

            if rec is not None:
                rec["frames"].append(resize90x160(fr))
                rec["actions"].append(a)
                rec["numeric"].append(num)

            n += 1
            if n % 30 == 0:
                el = time.time() - t0
                print(f"[{n:4d}] {n/el:4.2f}fps act={name_of(a):10s} {why:16s} "
                      f"hp={st['hp_self']} vs {st['hp_opp']}  dist={st['dist']}")

    except KeyboardInterrupt:
        pass

    if not args.dry_run:
        act.send("act1 %d" % STILL)   # 收尾：松开摇杆
    act.close()
    cap.close()

    print(f"\ndone {n} steps in {time.time()-t0:.1f}s")
    print("决策分布:", counts)

    if rec is not None and rec["frames"]:
        outdir = os.path.dirname(args.record) or "."
        os.makedirs(outdir, exist_ok=True)
        dist = {}
        bc = np.bincount(np.array(rec["actions"]), minlength=NUM_ACTIONS)
        for a in range(len(bc)):
            if bc[a]:
                dist[name_of(int(a))] = int(bc[a])
        np.savez_compressed(
            args.record,
            frames=np.stack(rec["frames"]),
            actions=np.array(rec["actions"], np.int16),
            numeric=np.stack(rec["numeric"]),
            meta=json.dumps({"source": "bot_rule",
                             "mode": "seq" if seq else "rule",
                             "n": len(rec["frames"]),
                             "action_hist": dist,
                             "counts": counts}),
        )
        print(f"saved {args.record}  frames={len(rec['frames'])}  action_hist={dist}")


if __name__ == "__main__":
    main()
