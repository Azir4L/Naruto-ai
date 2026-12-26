#!/usr/bin/env python
"""
agent.py —— PC 侧推理主循环（抓图 → 模型 → 注入）

  py agent.py --onnx ../models/bc.onnx
  py agent.py --onnx ../models/bc.onnx --dry-run      # 只推理不注入
  py agent.py --random                                # 随机策略（测链路）
  py agent.py --onnx ../models/bc.onnx --seconds 60

链路：
  nrtcap --tcp (640x360)  →  resize 160x90  →  float/255  →  ONNX img [1,3,90,160]
                            nrt_obs.numeric32() →       [1,32]  →  ONNX num
                          →  policy logits[20] → 掩码 → argmax → act1 <i>
                          →  nrtact --tcp → uinput → 游戏

观测特征用 nrt_obs.numeric32()、动作定义用 nrt_actions.py —— 与训练侧同一份实现。
"""
import argparse
import os
import sys
import time
from collections import deque

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

from nrtnet import ActClient, CapClient
from nrt_obs import StateExtractor, numeric32
import combat_logic as CL
import arena_rules as AR
from nrt_actions import SUB as SUB_IDX
from nrt_actions import (NUM_ACTIONS, ACTION_NAMES, STILL, CD, is_move,
                         name_of, FIRST_COMBO, COMBO_DEPENDS, cd_of,
                         ATTACK, SKILL1, SKILL2, SKILL3, SUB, SUMMON, SCROLL,
                         DEFENSIVE_RESOURCES)


def resize90x160(fr):
    try:
        from PIL import Image
        return np.asarray(Image.fromarray(fr).resize((160, 90), Image.BILINEAR),
                          dtype=np.uint8)
    except Exception:
        h, w = fr.shape[:2]
        ys = (np.arange(90) * h // 90).astype(np.int32)
        xs = (np.arange(160) * w // 160).astype(np.int32)
        return np.ascontiguousarray(fr[ys][:, xs], dtype=np.uint8)


class Runner:
    def __init__(self, onnx_path, num_mean=None, num_std=None):
        import onnxruntime as ort
        self.sess = ort.InferenceSession(onnx_path, providers=["CPUExecutionProvider"])
        self.num_mean = num_mean
        self.num_std = num_std

    def infer(self, small_rgb, num):
        x = (small_rgb.astype(np.float32) / 255.0).transpose(2, 0, 1)[None]
        n = num[None].astype(np.float32)
        if self.num_mean is not None:
            n = (n - self.num_mean) / (self.num_std + 1e-6)
        pi, v, aux = self.sess.run(None, {"img": x, "num": n.astype(np.float32)})
        return pi[0], float(v[0])


def build_mask(st, cd_until, now):
    """
    动作可用性掩码。

    模型只学了「看到这样的画面该按什么」，它不懂技能在冷却中、不懂二技能
    吃能量、也不懂「连招的起手技被锁了就整条作废」。不掩码的话 argmax 会
    死死停在一个技能上然后被本地冷却拦住 —— 结果大部分帧什么都不发。

    三类约束（全部来自实测，见 nrt_actions 的 CD / ENERGY_*）：
      1. 本地计时器  —— 前摇/后摇，通用
      2. 能量门槛    —— 二技能及以二技能为起手的连招（用户确认二技能无固定 CD）
      3. 连招起手技  —— 起手技锁着，整条连招不可用

    掩码只负责**合法性**，不负责策略好坏：可行动作集里怎么选还是模型的事。
    """
    mask = np.ones(NUM_ACTIONS, dtype=bool)
    ch = float(st.get("chakra_self") or 0.0)

    # 单键：本地冷却未到 / 能量不够 → 不可用（普攻无 CD、不耗能，永远可用）
    for idx in (SKILL1, SKILL2, SKILL3, SUB):
        ok, _ = cd_of(idx, chakra=ch, cd_until=cd_until, now=now)
        if not ok:
            mask[idx] = False

    # 通灵/密卷：只认 UI 的「格子亮着」——
    # 它们不吃能量、图标每次对局都可能换（用户确认），唯一可靠信号是
    # 道具格有没有被冷却暗罩压下去（nrt_obs.items）。
    it = st.get("item_cd") or {}
    for idx, key in ((SUMMON, "summon"), (SCROLL, "scroll")):
        if it.get(key, 1) != 0:
            mask[idx] = False
        elif not cd_of(idx, cd_until=cd_until, now=now)[0]:
            mask[idx] = False

    # 连招：自身冷却 + 能量 + 起手技冷却都要过
    for idx in range(FIRST_COMBO, NUM_ACTIONS):
        ok, _ = cd_of(idx, chakra=ch, cd_until=cd_until, now=now)
        if not ok:
            mask[idx] = False

    if mask.sum() == 0:
        mask[:] = True       # 极端情况：全在冷却，至少还能走位
    return mask


KEY_OF = {SKILL1: "skill1", SKILL2: "skill2", SKILL3: "skill3", SUB: "substitute"}


def build_bias(st, sit, hit_at, now, opp=None, orc_points=4):
    """
    局面偏置 —— 和掩码分工明确：

      掩码（build_mask）：这个动作**能不能**用（冷却/能量/UI 就绪）
      偏置（本函数）  ：这个动作**该不该**用（优势该压、劣势该收）

    掩码是硬的，偏置是软的：偏置以乘积形式作用在概率上，模型仍然可以在
    偏置不利时选它（比如模型从画面上看出对手正在挨打），但默认会顺着
    资源局面走。这样既有战术纪律，又不至于把模型学到的操作细节压死。

    为什么需要它：bc21 跑 100 秒 hp_opp 纹丝不动、动作分布 39% 是普攻，
    因为示范数据里没有「什么时候该收」的样本。偏置把 combat_logic 的
    判断直接注入策略，不必再录一遍数据。
    """
    prefer, forbid = CL.resource_plan(st, sit, now=now, cd_until=None)
    b = np.ones(NUM_ACTIONS, dtype=np.float32)
    for i, a in enumerate(prefer):
        b[a] *= 4.0 if i == 0 else 2.0        # 越靠前权重越高
    for a in forbid:
        b[a] *= 0.05                          # 不是禁止，是强烈不推荐
    # 走位永远保留一点权重，否则被逼到墙角也没法脱身
    b[:9] = np.maximum(b[:9], 0.6)

    # ---- 叠加决斗场机制规则（替身窗口/保护/金刚体/距离分层）----
    if opp is not None:
        rule = AR.evaluate(st, opp, now, orc_points=orc_points)
        for a, w in rule["boost"].items():
            if a < NUM_ACTIONS:
                b[a] *= w
        for a in rule["forbid"]:
            if a < NUM_ACTIONS:
                b[a] *= 0.05
        for a in rule["hard"]:
            if a < NUM_ACTIONS:
                b[a] = 0.0
        # 走位保底：规则把技能全禁掉时不能原地卡死
        b[:9] = np.maximum(b[:9], 0.5)
        build_bias.last = rule
    return b


build_bias.last = None





class Hunter:
    """
    伤害反馈监督层 —— 模型不会「找敌人」，这一层负责兜底。

    实测：`hunt.py` 用「往一个方向走 → 连打 → 看血掉不掉」的闭环，
    90 秒能把对手血量从 0.987 压到 0.83（掉 15.5%）；而同一张地图上
    纯模型跑 90 秒 hp_opp 纹丝不动（0.9828 恒定），因为示范数据里
    「靠近对手」的样本太少，模型退化成原地普攻。

    所以这里不指望模型自己学会搜敌，而是在**它连续 IDLE_SECS 秒
    没造成任何伤害**时接管：按 45° 步进转向、走一小段、连打一轮，
    一旦确认掉血就把控制权交回模型（此时模型在近距离的连段表现
    比规则好，且能连贯接技能）。
    """

    def __init__(self, idle_secs=2.5, step_secs=0.55, swings=3, hit_eps=0.004):
        self.idle_secs = idle_secs
        self.step_secs = step_secs
        self.swings = swings
        self.hit_eps = hit_eps
        self.dir = 2                 # 从 E 开始扫
        self.last_dmg_t = 0.0
        self.last_hp = None
        self.phase = "model"         # model | probe
        self.phase_t = 0.0
        self.step_hp = None
        self.swing_left = 0
        self.probe_dir = 2

    def observe(self, hp, now):
        """每帧调用：记伤害、判定是否该接管。"""
        if self.last_hp is None:
            self.last_hp = hp
            self.last_dmg_t = now
        if hp < self.last_hp - self.hit_eps:
            self.last_dmg_t = now
            if self.phase == "probe":      # 确认打到了，交还控制权
                self.phase = "model"
        self.last_hp = hp

    def override(self, now):
        """返回要强制下发的动作索引，或 None 表示让模型照常决策。"""
        if self.phase == "model":
            if now - self.last_dmg_t < self.idle_secs:
                return None
            self.phase = "probe"
            self.phase_t = now
            self.probe_dir = self.dir
            self.step_hp = None
            self.swing_left = 0
            return self.probe_dir

        # probe 相位状态机：走 → 打 → 走 …
        dt = now - self.phase_t
        if dt < self.step_secs:
            return self.probe_dir
        need = self.step_secs + self.swings * 0.20
        if dt < need:
            return ATTACK
        # 一轮结束：没掉血就换方向
        self.dir = (self.dir + 1) % 8
        self.probe_dir = self.dir
        self.phase_t = now
        return self.probe_dir


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--onnx", default="../models/bc.onnx")
    ap.add_argument("--dry-run", action="store_true", help="只推理不注入")
    ap.add_argument("--no-hunt", action="store_true", help="关掉伤害反馈搜敌层")
    ap.add_argument("--random", action="store_true", help="随机策略（测链路）")
    ap.add_argument("--temp", type=float, default=1.0, help="采样温度")
    ap.add_argument("--sample", action="store_true", help="按概率采样（默认 argmax）")
    ap.add_argument("--seconds", type=float, default=0, help="0=一直跑")
    ap.add_argument("--act-port", type=int, default=9701)
    ap.add_argument("--cap-port", type=int, default=9702)
    ap.add_argument("--video", action="store_true",
                    help="用 screenrecord+ffmpeg 视频流（~80fps）替代 nrtcap（~3fps）")
    ap.add_argument("--video-fps", type=int, default=15, help="视频流采样帧率")
    ap.add_argument("--video-size", default="640x360")
    ap.add_argument("--save-frames", default="", help="把跑过的帧存成 npz")
    ap.add_argument("--mem-only", action="store_true",
                    help="纯内存模式：不连 nrtcap、不需要画面流。"
                         "设备侧 nrtcap 经常没起（9702 有 forward 但无进程监听），"
                         "而内存通道本来就够跑策略。")
    ap.add_argument("--num-source", choices=["mem24", "pix32"], default="mem24",
                    help="numeric 输入来源：mem24=从 NrtEnv 的 24 维契约投影"
                         "（与 train_ppo 同源，推荐）；pix32=老的 nrt_obs.numeric32")
    args = ap.parse_args()

    act = ActClient(port=args.act_port)

    # ---- 观测源：默认走内存 24 维契约，不再强依赖画面流 ----
    # 旧版这里无条件 `cap.read_header()`，而设备侧只有 nrtact/nrtread 两个
    # daemon，nrtcap 没跑 → ConnectionError: cap stream closed，一条命令都跑不通。
    env = None
    if getattr(args, "num_source", "mem24") == "mem24":
        import nrt_env
        env = nrt_env.NrtEnv(video=False, use_mem=True, hz=10.0)
        print("obs source = mem24（nrt_env 24 维契约，位置走 pos_live）")

    if getattr(args, "mem_only", False):
        cap = None
        w, h = 640, 360
        print("mem-only：不连画面流")
    elif args.video:
        from nrtvideo import VideoStream
        w, h = (int(x) for x in args.video_size.lower().split("x"))
        cap = VideoStream(w=w, h=h, fps=args.video_fps,
                          time_limit=int(args.seconds) + 30 if args.seconds else 180).start()
        print(f"video stream {w}x{h}@{args.video_fps}  actions={NUM_ACTIONS}")
    else:
        cap = CapClient(port=args.cap_port)
        w, h, _ = cap.read_header()
        print(f"stream {w}x{h}  actions={NUM_ACTIONS}")
    ext = StateExtractor(w, h)

    runner = None
    if not args.random:
        base = os.path.dirname(os.path.abspath(args.onnx))
        nm = os.path.join(base, "num_mean.npy")
        ns = os.path.join(base, "num_std.npy")
        num_mean = np.load(nm) if os.path.exists(nm) else None
        num_std = np.load(ns) if os.path.exists(ns) else None
        runner = Runner(args.onnx, num_mean, num_std)
        print(f"onnx: {args.onnx}  normalize={'yes' if num_mean is not None else 'no'}")
    else:
        print("random policy mode")

    saved = {"frames": [], "actions": [], "numeric": []} if args.save_frames else None
    hist = deque(maxlen=40)
    hunter = Hunter()
    cd_until = {}
    prev_move = STILL
    counts = {}
    # 对手状态追踪（替身 CD / 连段累计 / 保护阈值）
    opp = AR.OppTracker()
    # 奥义点：游戏不直接给，按「技能命中 +1、替身 -1」估算，上限 4
    orc_points = AR.ORC_MAX
    n = 0
    t0 = time.time()

    print("running…  Ctrl+C 结束")
    try:
        while True:
            if args.seconds and time.time() - t0 > args.seconds:
                break

            ts, fr = (None, None)
            if cap is not None:
                ts, fr = cap.next_frame()
            now = time.time()

            if env is not None:
                # 主路径：内存 24 维契约 → 投影成 num32 给旧 ONNX
                import obs_contract as OC
                obs24, num, st, loc = OC.from_env(env)
                ok, why = OC.check(obs24)
                if not ok:
                    # 坐标失效的帧不进训练集、也不做决策（保持上一个动作）
                    n += 1
                    hist.append(prev_move)
                    continue
                if fr is None:
                    fr = np.zeros((90, 160, 3), np.uint8)
            else:
                st = ext.state(fr)
                num = numeric32(st)
            hunter.observe(st["hp_opp"], now)

            if args.random:
                a = int(np.random.randint(0, NUM_ACTIONS))
                probs = None
            else:
                logits, val = runner.infer(resize90x160(fr), num)
                z = logits / max(1e-3, args.temp)
                z -= z.max()
                p = np.exp(z)
                p /= p.sum()

                mask = build_mask(st, cd_until, now)
                sit = CL.situation(st, opp_hit_recently_at=hunter.last_dmg_t or None,
                                   now=now)
                # 喂对手追踪器：血量变化 → 连段累计 / 保护判据
                dmg_now = opp.observe_hp(st["hp_opp"], now)
                if dmg_now > 1e-4:
                    # 真打中才回奥义点，避免空放虚高
                    orc_points = min(AR.ORC_MAX, orc_points + 1)
                pm = p * mask * build_bias(st, sit, hunter.last_dmg_t, now,
                                           opp=opp, orc_points=orc_points)
                if pm.sum() <= 1e-9:
                    pm = mask.astype(np.float32)
                pm = pm / pm.sum()

                a = int(np.random.choice(NUM_ACTIONS, p=pm)) if args.sample \
                    else int(pm.argmax())
                probs = p

            force = hunter.override(now) if not args.no_hunt else None
            if force is not None:
                if force != prev_move:
                    if not args.dry_run:
                        act.send("act1 %d" % force)
                    prev_move = force
                hist.append(force)
                counts[name_of(force)] = counts.get(name_of(force), 0) + 1
                n += 1
                if n % 30 == 0:
                    print(f"[{n}] {n/(time.time()-t0):5.1f}fps HUNT d={force} "
                          f"hp_opp={st['hp_opp']} chakra={st['chakra_self']}", flush=True)
                continue

            # 下发：摇杆持续动作去重；单键/连招按本地冷却 debounce
            if is_move(a):
                if a != prev_move:
                    if not args.dry_run:
                        act.send("act1 %d" % a)
                    prev_move = a
            else:
                if now >= cd_until.get(a, 0):
                    if not args.dry_run:
                        act.send("act1 %d" % a)
                    cd_until[a] = now + CD.get(a, 0.3)
                    # 替身消耗 1 奥义点；技能命中回 1 点（命中与否由
                    # opp.observe_hp 的掉血结果决定，见下方 dmg 分支）
                    if a == SUB_IDX:
                        orc_points = max(0, orc_points - AR.SUB_COST_ORC)

            hist.append(a)
            counts[name_of(a)] = counts.get(name_of(a), 0) + 1

            if saved is not None:
                saved["frames"].append(resize90x160(fr))
                saved["actions"].append(a)
                saved["numeric"].append(num)

            n += 1
            if n % 30 == 0:
                el = time.time() - t0
                if probs is not None:
                    top = np.argsort(-probs)[:3]
                    desc = " ".join(f"{name_of(i)}:{probs[i]:.2f}" for i in top)
                else:
                    desc = name_of(a)
                print(f"[{n:4d}] {n/el:4.2f}fps act={name_of(a):10s} "
                      f"({desc})  hp_opp={st['hp_opp']} chakra={st['chakra_self']}")

    except KeyboardInterrupt:
        pass

    if not args.dry_run:
        act.send("act1 %d" % STILL)   # 收尾：松开摇杆
    act.close()
    if cap is not None:
        cap.close()
    if env is not None:
        try:
            env.close()
        except Exception:
            pass

    print(f"\nstopped. {n} steps in {time.time()-t0:.1f}s")
    print("动作分布:", counts)

    if saved is not None and saved["frames"]:
        import json
        outdir = os.path.dirname(args.save_frames) or "."
        os.makedirs(outdir, exist_ok=True)
        np.savez_compressed(
            args.save_frames,
            frames=np.stack(saved["frames"]),
            actions=np.array(saved["actions"], np.int16),
            numeric=np.stack(saved["numeric"]),
            meta=json.dumps({"source": "agent", "onnx": args.onnx,
                             "n": len(saved["frames"]), "counts": counts}),
        )
        print(f"saved {args.save_frames}")


if __name__ == "__main__":
    main()
