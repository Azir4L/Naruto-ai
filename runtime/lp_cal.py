"""lp_cal.py —— 长按派生平A（c1La / c3La）的射程与朝向标定

为什么单独做一个标定脚本（2026-11-08）
────────────────────────────────────
`models/hold_cal_far.json` 里 c1La 16/16、c3La 16/16，但采集日志（1108 全批）
里这两招 c1La 7 次只中 1 次、c3La 1 次全空，而且失败样本的 dist 全在
0.78~1.85 —— 比 `DEFAULT_RANGE` 给的 0.70/0.45 还大。

两个疑点必须先分清：
  ① 是不是「决策时 dist 小、日志里的 dist 是出手后测的」？
     → 如果是，说明选择器没错，是**招式本身把人带走了**。
  ② 是不是**朝向**问题？
     → c1La = `tap 1`（一技能短）+ `combo 0 900`（普攻长按）。
       一技能是冲刺型（DASH skill1 = 4.82），背向 100% miss；
       但 `FACING_ALSO` 里只有三种奥义，c1La/c3La 从来不转身。

所以这个脚本把两件事分开量：
  - `--dist`  扫起手距离（先走到位、再转身、再放）
  - `--facing` / `--back`  同一距离下正向 vs 背向对照

判据沿用全项目唯一真值：`htable.read_pair()` 的对手血量比值。
"""
import argparse
import json
import os
import time

import nrtnet
import nrt_hold as H
import pos_live as PL
import field_norm as FN
import htable as HT
import panel as P
import relaunch as R

SQ2 = 2.0 ** 0.5
OUT = "../models/lp_cal.json"

# 八个号对应的世界方向（与 nrtact 的 do_move 一致）
DIR_UV = [(0.0, 1.0), (0.7071, 0.7071), (1.0, 0.0), (0.7071, -0.7071),
          (0.0, -1.0), (-0.7071, -0.7071), (-1.0, 0.0), (-0.7071, 0.7071)]

MOVE_EPS = 0.12
SETTLE_UP = 0.32      # 抬杆后必须留的空档（_pr5.py：12/12 生效）
SPAM_MS = 30


def uv(p):
    return (p[0], (p[1] + p[2]) / SQ2)


def hp_o():
    try:
        r = HT.read_pair()
        return None if not r else r[1]
    except Exception:
        return None


def here():
    r = PL.read() or {}
    return r.get("self"), r


def dir_facing(me, them):
    du = them[0] - me[0]
    dv = uv(them)[1] - uv(me)[1]
    L = (du * du + dv * dv) ** 0.5
    if L < 1e-6:
        return 8, 0.0
    du, dv = du / L, dv / L
    best, bv = 8, -9e9
    for d, (bu, bvv) in enumerate(DIR_UV):
        dot = du * bu + dv * bvv
        if dot > bv:
            best, bv = d, dot
    return best, bv


def stick(act, d, hold_s=0.22):
    """把摇杆推到 d 并保持 hold_s；返回是否真的动了。"""
    s0, _ = here()
    if s0 is None:
        return False
    t0 = time.time()
    while time.time() - t0 < hold_s:
        act.send("move %d" % d)
        time.sleep(SPAM_MS / 1000.0)
    time.sleep(0.10)
    s1, _ = here()
    if s1 is None:
        return False
    du = abs(s1[0] - s0[0])
    dv = abs(uv(s1)[1] - uv(s0)[1])
    return (du * du + dv * dv) ** 0.5 >= MOVE_EPS


def release(act):
    act.send("act1 8")
    time.sleep(SETTLE_UP)


def face(act, d, tries=3):
    """抬杆留空档后按 d 方向推一下，确认真的动了（_pr5.py 的 wake 思路）。"""
    release(act)
    for _ in range(tries):
        if d > 7:
            return True
        if stick(act, d, 0.16):
            release(act)
            return True
        release(act)
    return False


def walk_to(act, tgt, tol=0.22, max_ticks=120):
    """朝敌人走近/走远到 tgt 身位。返回最终 dist。"""
    for _ in range(max_ticks):
        s, r = here()
        if s is None or r.get("opp") is None:
            return None
        dist = r.get("dist")
        if dist is None:
            return None
        if abs(dist - tgt) <= tol:
            break
        d, dot = dir_facing(s, r["opp"])
        if dist > tgt:
            mv = d
        else:
            mv = (d + 4) % 8 if d <= 7 else 8
        if mv > 7:
            break
        act.send("move %d" % mv)
        time.sleep(0.10)
    release(act)
    s, r = here()
    return None if not r else r.get("dist")


def recenter(act, tol=1.4, max_ticks=90):
    for _ in range(max_ticks):
        s, _ = here()
        if s is None:
            return False
        if abs(s[0]) <= tol:
            release(act)
            return True
        d = 2 if s[0] < 0 else 6
        act.send("move %d" % d)
        time.sleep(0.10)
    release(act)
    return False


def settle(timeout=8.0, need=1.2):
    """等对手血量连续 need 秒不变（平A 尾段会晚 500ms 落地）。"""
    t0 = time.time()
    last = hp_o()
    stable = 0.0
    prev_t = time.time()
    while time.time() - t0 < timeout:
        time.sleep(0.10)
        h = hp_o()
        now = time.time()
        if h is not None and last is not None and abs(h - last) < 1e-6:
            stable += now - prev_t
            if stable >= need:
                return last
        else:
            stable = 0.0
        last = h if h is not None else last
        prev_t = now
    return last


def run_one(act, nm, tgt, back=False):
    import nrt_actions as A
    import autoplay as AP
    recenter(act)
    R.tap(1024, 88)
    time.sleep(1.8)
    settle()
    d = walk_to(act, tgt)
    s, r = here()
    if s is None or r.get("opp") is None:
        return {"ok": False, "why": "no_pos"}
    fd, dot = dir_facing(s, r["opp"])
    if back and fd <= 7:
        fd = (fd + 4) % 8
    face(act, fd)
    s, r = here()
    if s is None or r.get("opp") is None:
        return {"ok": False, "why": "no_pos2"}
    d0 = r.get("dist")
    h0 = settle()
    if h0 is None:
        h0 = hp_o()
    idx = AP.NAME_IDX[nm]
    H.press(act, idx)
    time.sleep(1.4)
    h1 = settle(need=1.0)
    if h1 is None:
        h1 = hp_o()
    return {"ok": True, "nm": nm, "tgt": tgt, "back": bool(back),
            "dist": None if d0 is None else round(d0, 3),
            "dot": round(dot, 3),
            "h0": h0, "h1": h1,
            "dmg": None if (h0 is None or h1 is None) else round(max(0.0, h0 - h1), 4)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--acts", default="c1La,c3La")
    ap.add_argument("--dists", default="0.30,0.50,0.70,0.95,1.30,1.70")
    ap.add_argument("--reps", type=int, default=2)
    ap.add_argument("--back", action="store_true")
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    acts = [x.strip() for x in a.acts.split(",") if x.strip()]
    dists = [float(x) for x in a.dists.split(",") if x.strip()]

    P.set_switch(P.SW_INF_FIRE, True)
    P.set_switch(P.SW_NO_REGEN, True)
    P.set_switch(P.SW_ENEMY_ATK, False)
    print("[lp_cal] 无尽火力=开 / 禁止回复=开 / 敌人攻击=关")

    act = nrtnet.ActClient()
    res = []
    try:
        for nm in acts:
            for tgt in dists:
                for k in range(a.reps):
                    r = run_one(act, nm, tgt, back=a.back)
                    res.append(r)
                    if r.get("ok"):
                        print("  %-6s tgt %.2f #%d  dist %-5s dot %-5s dmg %-8s"
                              % (nm, tgt, k, r["dist"], r["dot"], r["dmg"]))
                    else:
                        print("  %-6s tgt %.2f #%d  FAIL %s" % (nm, tgt, k, r["why"]))
    finally:
        release(act)
        act.close()

    # 汇总
    agg = {}
    for r in res:
        if not r.get("ok"):
            continue
        k = (r["nm"], r["tgt"])
        s = agg.setdefault(k, {"n": 0, "hit": 0, "dmg": 0.0, "ds": []})
        s["n"] += 1
        dmg = r.get("dmg")
        if dmg is not None and dmg > 0.005:
            s["hit"] += 1
            s["dmg"] += dmg
        if r.get("dist") is not None:
            s["ds"].append(r["dist"])
    print("\n=== 汇总 ===")
    for (nm, tgt) in sorted(agg):
        s = agg[(nm, tgt)]
        ds = s["ds"]
        print("%-6s tgt %.2f  n=%d hit=%d 均伤 %.4f  dist %.2f~%.2f"
              % (nm, tgt, s["n"], s["hit"],
                 s["dmg"] / s["n"] if s["n"] else 0,
                 min(ds) if ds else -1, max(ds) if ds else -1))

    out = {"ts": time.strftime("%Y-%m-%d %H:%M:%S"), "back": bool(a.back), "rows": res}
    try:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=1)
        print("落盘 ->", a.out)
    except Exception as e:
        print("落盘失败", e)


if __name__ == "__main__":
    main()
