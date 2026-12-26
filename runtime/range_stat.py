"""技能射程「统计标定」—— 每个距离点打 N 发，输出命中率而不是单点 max_hit。

## 为什么必须重做
`range_cal.json` 是「一个距离点打一发」采出来的。但实测证明**同一距离重复 8 次
只中 3 次**（skill2，dist 固定 0.12/0.55，复位+召唤流程完全一样）：

```
#0 dist=0.12 HIT   #1 dist=0.12 miss  #2 dist=0.55 miss  #3 dist=0.55 HIT
#4 dist=0.12 miss  #5 dist=0.12 miss  #6 dist=0.55 HIT   #7 dist=0.12 miss
```

原因（已排除的）：不是 CD（连打测试能量 4→4 不变）、不是朝向（三姿态实验
static/back/front 都中过）、不是 `act1 8` 打断（不打断组也只中 1/3）、
不是木桩回血（min==final，无回升）。

所以现存 `range_cal.json` 里的 `max_hit` 是**单次抽样**，可能偏高也可能偏低；
`c2a` 的 `max_hit=0.90` 与 `min_miss=0.90` 甚至自相矛盾。

## 本脚本口径
每个 (技能, 距离档) 打 `--reps` 发，每发都 `复位+召唤+走到目标距离`，
记录 `hit / dmg / 实际距离`，最后按距离档汇总**命中率**：
    hit_rate ≥ 0.8   → 可靠射程内
    hit_rate ≈ 0.5   → 边缘带
    hit_rate ≤ 0.2   → 射程外

产出 `models/range_stat.json`：每技能一条 `curve`（距离 → 命中率），
以及 `reliable`（命中率 ≥0.8 的最远距离）与 `edge`（首次掉到 ≤0.3 的距离）。

用法：
    py range_stat.py --acts 10,11,12,21,16 --dists 0.3,0.7,1.2,1.8,2.4,3.0 --reps 4
    py range_stat.py --acts 11 --dists 0.2,0.5,0.9 --reps 6
    py range_stat.py --show
    py range_stat.py --merge          # 把结果并入 range_cal.json 的 _stat 字段
"""
import argparse
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import pos_live as PM
import nrt_state as S
import relaunch as R
import panel as P
from nrtnet import ActClient

MODELS = os.path.join(HERE, "..", "models")
OUT = os.path.join(MODELS, "range_stat.json")
CAL = os.path.join(MODELS, "range_cal.json")

NAMES = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
         13: "sub", 15: "summon", 16: "scroll",
         17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a"}
HIT_EPS = 0.0015
SETTLE = 0.22       # 距离微调容差
_SQ2 = 2.0 ** 0.5
BUCKET = 0.30       # 距离分桶宽度（把实际距离聚到档位）
STEP_HOLD = 0.12    # 单步按住秒数（实测：0.08s≈0.36身位、0.12s≈0.54、0.36s≈1.80）


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset():
    R.tap(*P.HUD_RESET)
    time.sleep(1.75)


def summon():
    R.tap(*P.OPEN, wait=0.85)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.55)
    R.tap(*P.CLOSE, wait=0.6)
    time.sleep(0.9)


def gdist(a, b):
    """地面投影距离：x 轴 + (y,z) 的水平分量 (0,1,1)/√2。

    ★ 2026-11-04 修正：水平分量必须除以 √2，不是除以 2。
    坐标系是 x=(1,0,0)、水平=(0,1,1)/√2、高度=(0,1,-1)/√2，
    所以沿水平轴位移 d 对应 y、z 各变 d/√2，合起来是 (dy+dz)/√2 = d。
    写成 /2.0 会把水平位移算成 0.707 倍（距离被低估），
    实测差例：dx=9.82 dy+dz=-3.23 → 正确 10.082，错式 9.952。
    一律改为委托 field_norm，保证全项目只有一处定义。
    """
    try:
        import field_norm as _FN
        return _FN.ground_dist(a, b)
    except Exception:
        dx = a[0] - b[0]
        dh = (a[1] - b[1] + a[2] - b[2]) / _SQ2
        return (dx * dx + dh * dh) ** 0.5


def step(act, idx, hold=STEP_HOLD):
    """按一个方向走 hold 秒，返回我方真实位移（地面投影）。按住太短会完全不动 —— 实测 0.10s 无效。"""
    a = PM.read()["self"]
    act.send("act1 %d" % idx)
    time.sleep(hold)
    act.send("act1 8")
    time.sleep(0.16)
    return gdist(PM.read()["self"], a)


def away_dir():
    s = PM.read()
    return 6 if s["opp"][0] >= s["self"][0] else 2


def to_dir():
    return 2 if away_dir() == 6 else 6


def walk_to(act, target, tol=SETTLE, max_steps=24):
    """把地面距离调到 target 附近，返回实际距离。

    两个必须做的动作（否则会卡在墙上原地不动、实际距离永远是 0.12）：
      1. 每步后校验我方真的移动了（|Δself|>0.08），没动就换成斜向/垂直方向脱墙；
      2. 按住时长用 STEP_HOLD（0.10s 实测完全无效，需要 ≥0.35s）。
    """
    stuck = 0
    for _ in range(max_steps):
        d = PM.read()["dist"]
        if abs(d - target) <= tol:
            return d
        want = away_dir() if d < target else to_dir()
        moved = step(act, want)
        if moved < 0.08:
            # 被墙/边界卡住 → 用斜向或垂直方向脱身
            stuck += 1
            alt = (want + (3 if want in (0, 2, 4, 6) else 1)) % 8
            moved2 = step(act, alt)
            if moved2 < 0.08:
                step(act, (want + 6) % 8)     # 反方向兜底
            if stuck >= 6:
                break
        else:
            stuck = 0
    return PM.read()["dist"]


def fire_watch(act, idx, secs=2.2, period=0.09):
    """按技能并监视血量，返回 (dmg, hit, 落地时刻)。"""
    h0 = hp_opp()
    t0 = time.time()
    act.send("act1 %d" % idx)
    lo, at = h0, None
    while time.time() - t0 < secs:
        time.sleep(period)
        h = hp_opp()
        if h < lo - 1e-5:
            lo = h
            if at is None:
                at = round(time.time() - t0, 2)
    dmg = h0 - lo          # 用历史最小值，避免「回血」把命中抹平
    return round(float(dmg), 4), bool(dmg > HIT_EPS), at


def one_rep(act, idx, target):
    reset()
    summon()
    d = walk_to(act, target)
    dmg, hit, at = fire_watch(act, idx)
    return {"d": round(float(d), 3), "target": target, "dmg": dmg,
            "hit": hit, "at": at}


def bucket_of(d):
    return round(round(d / BUCKET) * BUCKET, 2)


def curve_of(rows):
    by = {}
    for r in rows:
        by.setdefault(bucket_of(r["d"]), []).append(r)
    out = []
    for b in sorted(by):
        rs = by[b]
        out.append({"d": b, "n": len(rs),
                    "hits": sum(1 for x in rs if x["hit"]),
                    "rate": round(sum(1 for x in rs if x["hit"]) / float(len(rs)), 3),
                    "dmg_avg": round(sum(x["dmg"] for x in rs) / len(rs), 4)})
    return out


def analyse(rows):
    c = curve_of(rows)
    good = [x["d"] for x in c if x["rate"] >= 0.8]
    edge = [x["d"] for x in c if 0.2 < x["rate"] < 0.8]
    bad = [x["d"] for x in c if x["rate"] <= 0.2]
    return {"curve": c,
            "reliable": max(good) if good else None,
            "edge": min(edge) if edge else (min(bad) if bad else None),
            "dead": min(bad) if bad else None}


def show():
    with open(OUT, "r", encoding="utf-8") as f:
        d = json.load(f)
    print("pid %s  ts %s" % (d.get("pid"), time.strftime("%H:%M:%S", time.localtime(d.get("ts", 0)))))
    for k in sorted(d.get("skills", {})):
        v = d["skills"][k]
        a = v["analysis"]
        print("%-7s reliable=%-5s edge=%-5s   曲线 %s"
              % (k, a["reliable"], a["edge"],
                 "  ".join("%.2f:%.2f(%d)" % (c["d"], c["rate"], c["n"]) for c in a["curve"])))


def merge():
    """把统计结果并进 range_cal.json 的 `_stat` 字段（不删原有 max_hit）。"""
    with open(OUT, "r", encoding="utf-8") as f:
        st = json.load(f)
    try:
        with open(CAL, "r", encoding="utf-8") as f:
            cal = json.load(f)
    except Exception:
        cal = {"skills": {}}
    cal.setdefault("skills", {})
    for k, v in st.get("skills", {}).items():
        rec = cal["skills"].setdefault(k, {})
        rec["_stat"] = {"reliable": v["analysis"]["reliable"],
                        "edge": v["analysis"]["edge"],
                        "curve": v["analysis"]["curve"],
                        "reps": v.get("reps"),
                        "pid": st.get("pid")}
        # 用统计出来的可靠射程覆盖单次抽样的 max_hit（更可信）
        if v["analysis"]["reliable"] is not None:
            rec["max_hit_stat"] = v["analysis"]["reliable"]
    cal.setdefault("_stat_ts", st.get("ts"))
    with open(CAL, "w", encoding="utf-8") as f:
        json.dump(cal, f, ensure_ascii=False, indent=1)
    print("已并入 %s" % CAL)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="10,11,12,21,16")
    ap.add_argument("--dists", default="0.3,0.7,1.2,1.8,2.4,3.0")
    ap.add_argument("--reps", type=int, default=4)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--reset-file", action="store_true")
    args = ap.parse_args()

    if args.show:
        show()
        return
    if args.merge:
        merge()
        return

    rd = S.reader()
    if rd and rd.pid() != int(S._pid_int()):
        rd.set_pid(int(S._pid_int()))

    acts = [int(x) for x in args.acts.split(",")]
    dists = [float(x) for x in args.dists.split(",")]

    if args.reset_file or not os.path.exists(OUT):
        out = {"pid": int(S._pid_int()), "ts": time.time(), "skills": {}}
    else:
        with open(OUT, "r", encoding="utf-8") as f:
            out = json.load(f)

    act = ActClient()
    t_all = time.time()
    for idx in acts:
        name = NAMES.get(idx, "act%d" % idx)
        print("\n=== %s (act1 %d)  %d 档 × %d 发 ===" % (name, idx, len(dists), args.reps),
              flush=True)
        rows = []
        for target in dists:
            for r in range(args.reps):
                try:
                    row = one_rep(act, idx, target)
                except Exception as e:
                    print("    target=%.2f #%d 出错 %s" % (target, r, e), flush=True)
                    continue
                rows.append(row)
                print("    target=%.2f  d=%.2f  dmg=%+.4f  %-4s @%s"
                      % (target, row["d"], row["dmg"],
                         "HIT" if row["hit"] else "miss", row["at"]), flush=True)
        ana = analyse(rows)
        print("  → reliable=%s  edge=%s" % (ana["reliable"], ana["edge"]), flush=True)
        out["skills"][name] = {"act": idx, "reps": args.reps, "rows": rows,
                               "analysis": ana}
        out["ts"] = time.time()
        with open(OUT, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)

    print("\n总耗时 %.1f min" % ((time.time() - t_all) / 60.0))
    show()
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
