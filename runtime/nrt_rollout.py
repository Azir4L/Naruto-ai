#!/usr/bin/env python
"""
nrt_rollout.py —— 阶段 2 交付：动作闭环 + 训练数据采集

闭环（deepseek 六阶段方案的验收项）：
    read state_t  →  inject action_t  →  wait  →  read state_{t+1}

与 nrt_env.py 的区别：
  - **不截图**。状态全部来自 nrtread（/proc/pid/mem），单次 ~0.5 ms。
    只有「奥义点」和「距离」还需要画面（已标定，且不是每一步都要）。
  - 动作走 nrtact 持久 TCP，不用 `adb shell input tap`（每次 fork 400 ms）。
  - 产出 JSONL：每行 {t, pid, hp_s, hp_o, orbs, action, dmg_dealt, dmg_taken, dt}
    可直接喂给 train/train_bc.py 做行为克隆，或 train/train_ppo.py 做离线分析。

子命令：
    --reset              复位 + 召唤对手（造一个干净开局）
    --collect N          跑 N 步，落 .cap/rollout-<ts>.jsonl
    --policy round|random|front   技能轮转 / 随机 / 一直往前压
    --episodes K         跑 K 局（每局先 reset+summon）

用法：
    py nrt_rollout.py --reset
    py nrt_rollout.py --collect 200 --policy round
"""
import argparse
import json
import os
import random
import time

import nrt_actions as A
import nrt_state as S
import panel as P


def _orb_tracker():
    """奥义点计数器（0 ms）。用法见 orb_tracker.py 顶部。"""
    try:
        import orb_tracker
        return orb_tracker.get_global()
    except Exception:
        return None


# 2026-11-17 MuMu 迁移：adb/序列号统一走 adb_path（环境变量优先）。
# nrt_rollout 的 sys.path 由 nrt_state 顶部插入，但 find_adb 不能依赖别人的副作用，
# 这里再显式补一次（重复 insert 同一个目录无副作用）。
import sys as _sys
_sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from adb_path import find_adb as _find_adb, find_serial as _find_serial  # noqa: E402

ADB = _find_adb()
SERIAL = _find_serial()
_HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(_HERE, "..", ".cap")

# 与 device/nrtact.c 的 nrt_btn_pos 一致（2026-11-02 全量重标定）
BTN = {"attack": 0, "skill1": 1, "skill2": 2, "skill3": 3,
       "sub": 4, "summon": 6, "scroll": 7}
DIR = {"N": 0, "NE": 1, "E": 2, "SE": 3, "S": 4, "SW": 5, "W": 6, "NW": 7}
# 动作名 -> 22 维动作索引（与 runtime/nrt_actions.py 的契约一致）
ACT_IDX = {
    "N": 0, "NE": 1, "E": 2, "SE": 3, "S": 4, "SW": 5, "W": 6, "NW": 7,
    "still": 8, "noop": 8, "wait": 8,
    "attack": 9, "skill1": 10, "skill2": 11, "skill3": 12,
    "sub": 13, "substitute": 13, "extra": 14,
    "summon": 15, "scroll": 16,
    "c1a": 17, "c1c2": 18, "c2a": 19, "c3c2": 20, "c3a": 21,
}
HUD_RESET = (1024, 88)


class Act:
    """nrtact 持久连接。"""

    def __init__(self):
        import nrtnet
        self.c = nrtnet.ActClient()

    def tap(self, name, hold_ms=None):
        i = BTN[name] if isinstance(name, str) else int(name)
        self.c.send("combo %d %d" % (i, hold_ms) if hold_ms else "tap %d" % i)

    def move(self, d, secs=0.35):
        self.c.send("move %d" % (DIR[d] if isinstance(d, str) else int(d)))
        time.sleep(secs)
        self.c.send("release")

    def pair(self, a, b, gap=95):
        self.c.send("pair %d %d %d" % (BTN[a], BTN[b], gap))

    def close(self):
        try:
            self.c.close()
        except Exception:
            pass


def state_fast():
    """只读内存血量：0.4 ms。返回 (self_ratio, opp_ratio)。"""
    r = S.read(validate=False, with_orbs=False)
    if not r:
        return None, None
    return r["self"]["ratio"], r["opp"]["ratio"]


def state_full():
    """带奥义点。我方走 orb_tracker 计数器（0 ms），对手仍要截图。"""
    r = S.read(validate=False, with_orbs=True, with_opp_orbs=True)
    if not r:
        return None
    orbs = r.get("orbs") or {}
    return {"self": r["self"]["ratio"], "opp": r["opp"]["ratio"],
            "orbs_self": orbs.get("self", 4), "orbs_opp": orbs.get("opp", 4)}


def prepare(reset=True, summon=True):
    """复位 + 把对手传送到身边：造一个「必定在射程内」的开局。"""
    if reset:
        import relaunch as R
        R.tap(*HUD_RESET)
        time.sleep(0.9)
        # 复位 → 奥义点回满（用户 m11629）
        orb = _orb_tracker()
        if orb is not None:
            orb.on_reset()
    if summon:
        P.summon_enemy()
        time.sleep(0.8)


def policy_fn(name, t, st):
    """返回动作名。

    现有数据（2994 步）的致命缺陷：**只有 skill1/skill2/skill3/attack/still 五种动作，
    移动（0..7）与连招（17..21）一条都没有**。BC 学不到「怎么走位」「怎么用变招」。

    所以新增两个覆盖更全的策略：
      combo  按「走位 → 起手 → 变招 → 追打」的真实节奏循环，覆盖 0..7 与 17..21
      zone   只在命中窗口内出招，窗口外走位，模拟真人「先贴近再打」
    """
    if name == "round":
        return ("skill3", "skill1", "skill2", "skill1", "attack")[t % 5]
    if name == "random":
        return random.choice(["skill1", "skill2", "skill3", "attack",
                              "move_E", "move_W"])
    if name == "front":
        return ("move_E", "skill1", "attack")[t % 3]
    if name == "combo":
        # prepare() 里 summon_enemy() 已经把对手传送到身边 → 先打，不要先跑
        # 16 拍循环：4 拍输出（含变招）→ 2 拍走位拉开 → 4 拍输出 → 2 拍贴近 → 4 拍收尾
        seq = ("skill1", "attack", "c1a", "attack",
               "move_W", "move_W",
               "skill2", "c2a", "attack", "c1a",
               "move_E", "move_E",
               "skill3", "attack", "c3a", "still")
        return seq[t % len(seq)]
    if name == "zone":
        # 靠血量差判断是否在打得着的距离：上一拍有伤害就继续压，没伤害就走
        dmg = 0.0
        if isinstance(st, dict):
            dmg = float(st.get("dmg_dealt") or 0.0)
        if dmg > 0.0015:
            return ("attack", "c1a", "skill1", "c2a", "attack", "skill2")[t % 6]
        return ("move_E", "move_NE", "move_E", "move_SE")[t % 4]
    raise SystemExit("unknown policy " + name)


def do_action(act, a):
    """执行一个动作名或动作索引。

    **推荐直接传索引（0..21）** —— `nrtact act1 <idx>` 内部走 `do_index()`，
    覆盖完整 22 维空间：0..7 摇杆 / 8 静止 / 9..16 单键 / 17..21 连招(pair)。
    旧的名字路径只能打到 5 个单键，移动和连招全缺失。
    """
    if isinstance(a, int):
        act.c.send("act1 %d" % a)
        return
    if a.startswith("move_"):
        act.c.send("act1 %d" % DIR[a.split("_")[1]])
        return
    if a in ("still", "noop", "wait"):
        act.c.send("act1 8")
        return
    idx = ACT_IDX.get(a)
    if idx is None:
        raise SystemExit("unknown action " + a)
    act.c.send("act1 %d" % idx)


def wait_change(hp_s0, hp_o0, timeout=0.45, poll=0.012, eps=1e-4):
    """事件驱动等待：一旦血量有任何变化就立刻返回。

    固定 sleep(0.28) 的问题是：命中时白等 250ms，未命中时又可能等不够。
    改成轮询内存（1.25 ms/次）后，命中后 ~30ms 就能进入下一步。
    返回 (hp_s, hp_o, 实际耗时)。
    """
    t0 = time.time()
    s, o = hp_s0, hp_o0
    while time.time() - t0 < timeout:
        s2, o2 = state_fast()
        if s2 is not None:
            s, o = s2, o2
            if abs(s - hp_s0) > eps or abs(o - hp_o0) > eps:
                return s, o, time.time() - t0
        time.sleep(poll)
    return s, o, time.time() - t0


HIT_EPS = 0.0015   # 真命中阈值：0.0004 级别的抖动是内存写回的量化噪声（≈1242 点血）


def collect_pipelined(n=200, policy="round", tag="", hz=6.0, delay=0.50):
    """流水线采集：不等动作生效就发下一个，伤害延迟归属。

    为什么这样才快
    --------------
    实测（bench2/bench3）：「下发 → 内存掉血」恒定 ~228 ms，其中注入只占 0.04 ms，
    剩下全是游戏侧（起手动画 → 命中判定 → 扣血 → 写回内存）。
    所以「发一个动作、等它生效、再发下一个」这套串行等待，
    本质上是把游戏引擎的 228 ms 前摇当成了我们自己的开销。

    改成流水线后：
      * 每一步只花 `1/hz`（6 Hz = 167 ms）
      * 第 t 步观察到的掉血，归属于第 t-delay 步的动作
      * 这正是真实玩家和所有格斗游戏 RL（FootsiesGym 的 action_delay=8 帧）的做法

    参数
    ----
    hz    : 决策频率（5~7 Hz，见子 agent 的调参结论）
    delay : 延迟归属秒数。**实测 500 ms，不是 228 ms** —— 见下。

    ⚠ 延迟的真实值（2026-11-03 实测，8/8 一致）
    ------------------------------------------------
    6 Hz 下发一个 skill1，掉血固定出现在**第 3 步**（500 ms）。
    早先用 `bench2` 测的 228 ms 是「下发 → 内存首次变化」，
    但技能还有起手/前摇，真正扣血在 ~500 ms。
    所以延迟归属必须用 500 ms，`lag_steps = round(0.50 * hz)`，6 Hz 时 = 3 步。

    返回统计 dict。
    """
    act = Act()
    os.makedirs(CAP, exist_ok=True)
    path = os.path.join(CAP, "rollout-pipe-%s%s.jsonl"
                        % (time.strftime("%m%d-%H%M%S"), ("-" + tag) if tag else ""))
    f = open(path, "w", encoding="utf-8")
    orb = _orb_tracker()
    try:
        import orb_mem as _OM
    except Exception:
        _OM = None

    def _orbs_now():
        """奥义点：内存直读（0.44 ms）；读不到才退回事件计数器。"""
        if _OM is not None:
            try:
                n = _OM.get()
                if n is not None:
                    return int(n)
            except Exception:
                pass
        return int(orb) if orb is not None else None
    period = 1.0 / max(0.5, hz)
    lag_steps = max(1, int(round(delay / period)))

    hp_s, hp_o = state_fast()
    prev_s, prev_o = hp_s, hp_o
    hist = []                      # [(t, action, hp_s, hp_o)]
    t0 = time.time()
    nxt = t0
    dealt = taken = hits = 0
    burst_open = False
    burst_owner = None
    burst_total = 0.0
    lat = []
    bad_frames = 0                 # 坐标源失效的帧数（不参与训练，但保留在 jsonl 里可追溯）
    for t in range(n):
        nxt += period
        a = policy_fn(policy, t, {"dmg_dealt": burst_total if burst_open else 0.0,
                                  "hp_s": hp_s, "hp_o": hp_o})
        do_action(act, a)

        now = time.time()
        s2, o2 = state_fast()
        if s2 is not None:
            dd = max(0.0, prev_o - o2)
            dt_ = max(0.0, prev_s - s2)
            dealt += dd
            taken += dt_
            hit = dd > HIT_EPS
            if hit:
                hits += 1
                if orb is not None:
                    orb.on_hit()
            # 归属：一次命中的掉血会跨 2~3 步（血条动画 + 多段伤害），
            # 只有「上一拍没掉血」时的第一拍才算一次新命中，后续同属一次爆发。
            if hit and not burst_open:
                burst_owner = hist[-lag_steps][1] if len(hist) >= lag_steps else None
                burst_total = dd
                burst_open = True
            elif burst_open:
                if hit:
                    burst_total += dd
                else:
                    burst_open = False
            owner = burst_owner if burst_open else None
            # ---- 位置真值一起落盘（2026-11-04 新增）----
            # 之前 rec 里只有血量，没有位置，导致事后做不了「距离-命中」归因，
            # 也没法判断这一帧的坐标源是不是死的。现在每步都带，且带 pos_ok 标记。
            _loc = None
            try:
                import pos_live as _PL
                _pr = _PL.read()
                if _pr:
                    _s, _o = tuple(_pr["self"]), tuple(_pr["opp"])
                    if not any((v != v) or abs(v) > 1e4 for v in (_s + _o)):
                        import field_norm as _FN
                        _loc = {"self": [round(x, 4) for x in _s],
                                "opp": [round(x, 4) for x in _o],
                                "dist": round(_FN.ground_dist(_s, _o), 4)}
            except Exception:
                _loc = None
            rec = {"t": round(now - t0, 3), "i": t, "pid": int(S._pid_int()),
                   "hp_s": round(s2, 4), "hp_o": round(o2, 4),
                   "action": a, "owner": owner,
                   "dmg_dealt": round(dd, 5), "dmg_taken": round(dt_, 5),
                   "burst": round(burst_total, 5) if burst_open else 0.0,
                   "orbs": _orbs_now(),
                   "pos_ok": _loc is not None,
                   "loc": _loc}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            if _loc is None:
                bad_frames += 1
            prev_s, prev_o = s2, o2
            hp_s, hp_o = s2, o2
        if a == "sub" and orb is not None:
            orb.on_sub()
        hist.append((now, a, s2, o2))

        slack = nxt - time.time()
        lat.append(-slack if slack < 0 else 0.0)
        if slack > 0:
            time.sleep(slack)
        if t % 40 == 0:
            print("  [%3d] %-8s self %.3f opp %.3f  累计伤害 %.3f  命中 %d  orbs %s"
                  % (t, a, hp_s or 0, hp_o or 0, dealt, hits,
                     _orbs_now() if _orbs_now() is not None else "-"))
        if o2 is not None and o2 <= 0.002:
            print("  对手血空（%.1fs），本局结束" % (time.time() - t0))
            break
        if s2 is not None and s2 <= 0.002:
            print("  我方血空（%.1fs），本局结束" % (time.time() - t0))
            break
    f.close()
    dt = time.time() - t0
    lat.sort()
    print("=== collect-pipe ===")
    print("policy %s  步数 %d  用时 %.1fs  %.2f 步/s（目标 %.1f Hz，延迟归属 %d 步）"
          % (policy, t + 1, dt, (t + 1) / dt, hz, lag_steps))
    print("总伤害 %.4f  受伤 %.4f  命中步 %d" % (dealt, taken, hits))
    if bad_frames:
        print("★ 坐标源失效的帧 %d / %d (%.0f%%) —— 这些帧的 loc=null，"
              "训练前务必过滤（见 train/demo_audit.py）"
              % (bad_frames, t + 1, 100.0 * bad_frames / max(1, t + 1)))
    if lat:
        print("超时 median %.0f ms / p90 %.0f ms / max %.0f ms"
              % (lat[len(lat) // 2] * 1000, lat[int(len(lat) * 0.9)] * 1000,
                 lat[-1] * 1000))
    return {"steps": t + 1, "secs": dt, "hz": (t + 1) / dt,
            "dealt": dealt, "hits": hits, "path": path,
            "bad_frames": bad_frames}


def collect(n=200, policy="round", tag="", settle=None):
    """串行采集（每步等动作生效）。

    settle=None 走事件驱动（推荐）；给具体秒数则退回固定等待（对照用）。

    ⚠ 这是**对照基线**，不是主力。串行等待会把游戏 500ms 前摇算进我们的开销，
    实测只有 3.2~5.0 步/s；主力用 `collect_pipelined`（6 Hz 稳定）。
    """
    act = Act()
    os.makedirs(CAP, exist_ok=True)
    path = os.path.join(CAP, "rollout-%s%s.jsonl"
                        % (time.strftime("%m%d-%H%M%S"), ("-" + tag) if tag else ""))
    f = open(path, "w", encoding="utf-8")
    hp_s, hp_o = state_fast()
    orb = _orb_tracker()
    t0 = time.time()
    dealt = taken = 0.0
    hits = 0
    waits = []
    for t in range(n):
        a = policy_fn(policy, t, {"hp_s": hp_s, "hp_o": hp_o})
        ts = time.time()
        do_action(act, a)
        if settle is None:
            s2, o2, w = wait_change(hp_s, hp_o)
            waits.append(w)
        else:
            time.sleep(settle)
            s2, o2 = state_fast()
            w = settle
        if s2 is None:
            continue
        dd = max(0.0, hp_o - o2)
        dt_ = max(0.0, hp_s - s2)
        dealt += dd
        taken += dt_
        if dd > 1e-4:
            hits += 1
            if orb is not None:
                orb.on_hit()
        if a == "sub" and orb is not None:
            orb.on_sub()
        rec = {"t": round(time.time() - t0, 3), "pid": int(S._pid_int()),
               "hp_s": round(s2, 4), "hp_o": round(o2, 4),
               "action": a, "dmg_dealt": round(dd, 5),
               "dmg_taken": round(dt_, 5),
               "orbs": int(orb) if orb is not None else None,
               "dt": round(time.time() - ts, 4)}
        f.write(json.dumps(rec, ensure_ascii=False) + "\n")
        hp_s, hp_o = s2, o2
        if t % 20 == 0:
            print("  [%3d] %-8s self %.3f opp %.3f  累计伤害 %.3f  命中 %d"
                  % (t, a, s2, o2, dealt, hits))
        if o2 <= 0.002:
            print("  对手血空（%.1fs），本局结束" % (time.time() - t0))
            break
        if s2 <= 0.002:
            print("  我方血空（%.1fs），本局结束" % (time.time() - t0))
            break
    f.close()
    dt = time.time() - t0
    print("=== collect ===")
    print("policy %s  步数 %d  用时 %.1fs  %.2f 步/s" % (policy, t + 1, dt, (t + 1) / dt))
    print("总伤害 %.4f  受伤 %.4f  命中步 %d" % (dealt, taken, hits))
    if waits:
        ws = sorted(waits)
        print("等待 median %.0f ms / p90 %.0f ms / max %.0f ms（固定等待模式时为 %.0f ms）"
              % (ws[len(ws) // 2] * 1000, ws[int(len(ws) * 0.9)] * 1000,
                 ws[-1] * 1000, (settle or 0) * 1000))
    print("数据 ->", path)
    act.close()
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reset", action="store_true")
    ap.add_argument("--collect", type=int, default=0)
    ap.add_argument("--policy", default="round")
    ap.add_argument("--episodes", type=int, default=0)
    ap.add_argument("--steps", type=int, default=150)
    ap.add_argument("--state", action="store_true")
    ap.add_argument("--pipe", type=int, default=0, help="流水线采集步数（主力）")
    ap.add_argument("--hz", type=float, default=6.0)
    ap.add_argument("--delay", type=float, default=0.50)
    ap.add_argument("--tag", default="", help="文件名后缀，便于区分不同策略/忍者")
    args = ap.parse_args()

    if args.state:
        print(json.dumps(state_full(), ensure_ascii=False))
        return
    if args.reset:
        prepare()
        print("已复位 + 召唤对手：self %.3f opp %.3f" % state_fast())
        return
    if args.collect:
        collect(args.collect, args.policy, tag=args.tag)
        return
    if args.pipe:
        prepare()
        collect_pipelined(args.pipe, args.policy, tag=args.tag,
                          hz=args.hz, delay=args.delay)
        return
    if args.episodes:
        for k in range(args.episodes):
            print("--- 第 %d 局 ---" % (k + 1))
            prepare()
            collect(args.steps, args.policy,
                    tag=(args.tag + "-" if args.tag else "") + "ep%d" % k)
        return
    ap.print_help()


if __name__ == "__main__":
    main()
