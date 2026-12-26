# -*- coding: utf-8 -*-
"""量「技能后到底锁多久」——`_atk_hold` 的拍数该是多少。

## 为什么做

`autoplay.py` 在放完技能后强制 still 若干拍（`_atk_hold = {"skill2":9,
"c1c2":6, "c2a":6}.get(sk, 5)`），理由是「前摇硬直期间发方向键会打断技能」。
两件事已经把它证伪/半证伪：

  · `hold_probe.py`：技能后立刻走位**完全不取消伤害**（8 个技能 delay 0~12
    全命中，均伤无趋势）。
  · `move_lock.py`：skill3 / ult_a 期间连续 4 拍同向 act1，位移恒 0.000
    —— 摇杆本来就被锁，那 5 拍 still 是纯 no-op（不亏也不赚）。

但「4 拍内推不动」不等于「5 拍后就推得动」。拍数猜大了就是在白等，
猜小了会在真正锁定期发方向键（目前证据是发了也无害，所以真正的代价
只是**决策频率**：still 那拍什么都做不了，包括本来可以开始下一招）。

## 怎么量

每拍发一次 `act1 <dir>`（do_move 只 finger_move，等于一直按住），
同一时刻 20 Hz 采样坐标。第 k 拍之后的位移 = 该拍结束时的位置与本拍
开始时位置的差。第一个位移 > 0.10 身位的拍，就是「能动了」的时刻。

## 判据

正常走位每拍约 0.55 身位（历史实测），所以 > 0.10 一定是真的在动，
不是插值噪声（静止时坐标抖动 < 0.005）。取 3 次重复的最小值当恢复拍数。
"""
import sys
import time

import relaunch as R
import pos_live as PL
import nrtnet as NET
import nrt_hold as H
import nrt_actions as A
import autoplay as AP
import htable as HT
import field_norm as FN

D = 2          # 走位方向：2 = +x（东）。选东是因为我在 x=+7.7 时会顶墙，
                # 所以每次先回中场再测。
MOVE_TH = 0.10
SAMPLES = 14   # 每拍采几帧（0.05s 一帧，覆盖 0.7s）


def d3(a, b):
    return FN.ground_dist(tuple(a), tuple(b))


def walk_to(x_target, timeout=6.0):
    """把角色走到 |x − x_target| < 0.6（发 act1 2/6，不松摇杆直到到位）。"""
    t0 = time.time()
    while time.time() - t0 < timeout:
        r = PL.read()
        x = r["self"][0]
        if abs(x - x_target) < 0.6:
            break
        d = 2 if x < x_target else 6
        AP.Expert  # noqa —— 只为确认 autoplay 已导入
        _send_move(d, 0.18)
    _send_move(8, 0.12)


def _send_move(d, hold):
    import nrtnet
    g = _ACT
    g.send("act1 %d" % d)
    time.sleep(hold)


_ACT = None


def measure(idx, name, reps=3):
    """返回 (恢复拍数, 逐拍位移列表)。"""
    best = None
    for _ in range(reps):
        # 每次从中间起手，保证朝东有 7 个身位可走
        walk_to(0.0)
        time.sleep(0.5)
        r0 = PL.read()
        # ★ 面对敌人再放招（冲刺型技能方向由朝向决定）
        if r0.get("opp"):
            try:
                ex = AP.Expert(_ACT, inject=False)
                d = ex.dir_toward(r0["self"], r0["opp"])
                _ACT.send("act1 %d" % d)
                time.sleep(0.16)
                _ACT.send("act1 8")
                time.sleep(0.10)
            except Exception:
                pass
        base = PL.read()["self"]
        H.press(_ACT, idx)
        t0 = time.time()
        disps = []
        for k in range(10):
            _ACT.send("act1 %d" % D)      # 第 k 拍：按东
            time.sleep(0.10)
            s1 = PL.read()["self"]
            disps.append(round(d3(base, s1), 3))
            base = s1
            # 采几帧看这一拍内部还在不在动（可选，这里省掉）
        _ACT.send("act1 8")
        rec = None
        for k, v in enumerate(disps):
            if v >= MOVE_TH:
                rec = k
                break
        if rec is not None and (best is None or rec < best):
            best = rec
        print("  %-8s rep d=%s rec=%s" % (name, disps, rec))
        time.sleep(0.6)
    return best


def main():
    global _ACT
    AP.yield_panel(2400)
    pid = R.pid()
    print("pid", pid)
    _ACT = NET.ActClient()
    try:
        R.tap(1024, 88)
        time.sleep(1.8)
        import panel as P
        P.summon_enemy()
        time.sleep(1.0)
        print("pair", HT.read_pair())

        targets = [(12, "skill3"), (10, "skill1"), (11, "skill2"),
                   (17, "c1a"), (21, "c3a"), (9, "attack")]
        out = {}
        for idx, nm in targets:
            if int(idx) >= int(A.FIRST_HOLD):
                continue
            rec = measure(idx, nm)
            out[nm] = rec
            print("  => %s 恢复拍数 %s" % (nm, rec))
        print("=== 汇总 ===")
        for k, v in out.items():
            print("%-8s %s" % (k, v))
        import json
        import io
        io.open("../models/skill_recover.json", "w", encoding="utf-8").write(
            json.dumps(out, ensure_ascii=False, indent=1))
        print("saved ../models/skill_recover.json")
    finally:
        try:
            _ACT.close()
        except Exception:
            pass
        AP.resume_panel()


if __name__ == "__main__":
    main()
