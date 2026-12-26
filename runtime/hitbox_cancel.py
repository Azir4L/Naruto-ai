"""两件事一次定案：`act1 8` 是否打断前摇 + 木桩是否进保护。

## 已测到的事实
```
skill2 (act1 11)  按下 → 伤害在 t≈0.88 s 落地（前摇近 1 秒）
skill1 (act1 10)  按下 → 伤害在 t≈0.35 s 落地
skill2 再按一次   4 s 内 0 伤害
```
之前所有标定脚本都用 `step()` / `fire()`，它们在「按下 → sleep → `act1 8`」。
`act1 8` 是 still（回中），如果它会被游戏当成「取消前摇」，那么：
  * 每个技能只能吃到「hold 时长内已起手的部分」
  * 第二次连按会因为「上一次还在前摇 / 刚被取消」而空放

## 本脚本 A/B 对照
  A 组（**不打断**）：按下 → sleep(wait) → 再按下（全程不发 `act1 8`）
  B 组（**打断**）  ：按下 → sleep(0.20) → `act1 8` → sleep(wait)  ← 现有脚本的做法
每组连按 3 次，记录每次是否掉血、掉在什么时刻。

## 判读
  A 组 3 次都中 → `act1 8` 是元凶，**所有标定脚本必须改成不打断**
  A 组也只有第 1 次中 → 是真的资源/保护机制
  B 组全 miss → 现有 `range_cal.json` 全部作废，需重标

用法：
    py hitbox_cancel.py --act 11 --wait 2.5 --times 3
    py hitbox_cancel.py --act 10 --wait 1.5 --times 3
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
OUT = os.path.join(MODELS, "hitbox_cancel.json")
HIT_EPS = 0.0015


def hp_opp():
    return S.read(validate=False, with_orbs=False)["opp"]["ratio"]


def reset_summon(dist=1.0, tol=0.22):
    R.tap(*P.HUD_RESET)
    time.sleep(1.9)
    R.tap(*P.OPEN, wait=0.8)
    R.tap(*P.BTN_MOVE_ENEMY, wait=1.6)
    R.tap(*P.CLOSE, wait=0.6)
    time.sleep(1.0)
    return PM.read()["dist"]


def press_watch(act, idx, secs=3.0, cancel_at=None, period=0.10):
    """按下 idx → 每 period 读一次血量；cancel_at 不为 None 时在该时刻发 act1 8。"""
    h0 = hp_opp()
    t0 = time.time()
    act.send("act1 %d" % idx)
    prev = h0
    hit_at = None
    cancelled = False
    while True:
        time.sleep(period)
        el = time.time() - t0
        h = hp_opp()
        if abs(h - prev) > 1e-4 and hit_at is None:
            hit_at = round(el, 2)
        prev = h
        if cancel_at is not None and not cancelled and el >= cancel_at:
            act.send("act1 8")
            cancelled = True
        if el >= secs:
            break
    dmg = h0 - hp_opp()
    return {"dmg": round(float(dmg), 4), "hit": bool(dmg > HIT_EPS), "at": hit_at}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=11)
    ap.add_argument("--wait", type=float, default=2.5)
    ap.add_argument("--times", type=int, default=3)
    ap.add_argument("--dist", type=float, default=1.0)
    args = ap.parse_args()

    rd = S.reader()
    if rd and rd.pid() != int(S._pid_int()):
        rd.set_pid(int(S._pid_int()))
    act = ActClient()

    out = {"pid": int(S._pid_int()), "ts": time.time(), "act": args.act,
           "wait": args.wait, "groups": {}}

    for label, cancel_at in (("A_no_cancel", None), ("B_cancel_020", 0.20)):
        print("\n=== %s  (act1 %d) ===" % (label, args.act), flush=True)
        d = reset_summon(args.dist)
        print("  就位 dist=%.2f" % d, flush=True)
        rows = []
        for i in range(args.times):
            r = press_watch(act, args.act, secs=args.wait, cancel_at=cancel_at)
            rows.append(r)
            print("    #%d dmg=%+.4f %-4s 落地 t=%s"
                  % (i, r["dmg"], "HIT" if r["hit"] else "miss", r["at"]), flush=True)
            time.sleep(0.2)
        out["groups"][label] = {"dist": round(float(d), 3), "rows": rows,
                                "hits": sum(1 for x in rows if x["hit"])}

    a = out["groups"]["A_no_cancel"]
    b = out["groups"]["B_cancel_020"]
    print("\n=== 判读 ===")
    if a["hits"] == args.times and b["hits"] == 0:
        v = "★ `act1 8` 就是元凶：不打断全中，打断全空 → 所有标定脚本必须去掉 act1 8"
    elif a["hits"] == args.times:
        v = "不打断全中、打断也有命中 → `act1 8` 有干扰但不是唯一原因"
    elif a["hits"] == 1:
        v = "不打断也只中第 1 次 → 真是资源/保护门控（不是脚本问题）"
    elif a["hits"] > b["hits"]:
        v = "不打断 %d/%d vs 打断 %d/%d → `act1 8` 有明确负作用" % (
            a["hits"], args.times, b["hits"], args.times)
    else:
        v = "两组都是 %d/%d 与 %d/%d，无显著差异" % (
            a["hits"], args.times, b["hits"], args.times)
    print("  " + v)
    out["verdict"] = v

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    print("-> %s" % OUT)


if __name__ == "__main__":
    main()
