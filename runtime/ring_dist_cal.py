# -*- coding: utf-8 -*-
"""ring_dist_cal —— 用「对手脚下光环的屏幕像素」反推世界距离（无需召唤版）。

## 为什么这条路值得走
内存里找了 18 版都没找到敌方实时 Transform（见 `docs/COORD_FINAL.md` 证伪清单）。
但对手脚下有一个**橙色光环**，`runtime/nrt_ring.py` 能稳定检测（实测 6 拍 5 中）。
相机跟随我方 → 对手的屏幕像素位置与「我方世界坐标」构成线性关系，
于是只要标定出 px/身位，就能从像素反推距离 —— 完全绕开内存。

## 关键：不要召唤
召唤会把敌人放到我身上，两个光环重叠、被身体压住，`opp_px` 直接丢失
（实测 6 档全部「召唤后光环丢失」）。所以改成：
**复位一次（敌人回原位当木桩）→ 我方沿 u 走到一串已知位置 → 每处拍一次**
记录 `(self_u, px)`。敌人不动，于是 `px = a + k * (u_enemy − self_u)`，
`k` 就是我们要的「px / 身位」，而 `u_enemy = a/k` 顺手也拿到了（免费的敌方坐标！）。

## 输出
`models/ring_scale.json`：`{"pid","k_px_per_u","u_self_at_center","u_enemy","r2","n","t"}`
`dist ≈ |u_enemy − u_self|`（u 轴分量）；v 轴分量另用高度/纵深校正，先只做 u。

用法：py ring_dist_cal.py [--us -6,-4,-2,0,2,4,6] [--reps 1]
"""
import argparse
import json
import math
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_ring
import panel as P
import pos_live as PM
import pos_rebuild as PR
import relaunch as R
import shot

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "ring_scale.json")
HUD_RESET = (1024, 88)


def ring_x(tries=4):
    for _ in range(tries):
        im = shot.full()
        r = nrt_ring.locate(im)
        if r.get("opp_px"):
            return r["opp_px"][0], r["opp_px"][1], im.shape[1], im.shape[0]
        time.sleep(0.10)
    return None, None, None, None


def go_u(act, target_u, tol=0.35):
    """把 self 的 u 开到 target_u（按实际坐标闭环，撞墙/被挡时反向）。"""
    for _ in range(40):
        cur = PM.read()["self"][0]
        rem = target_u - cur
        if abs(rem) <= tol:
            return cur
        d = 2 if rem > 0 else 6
        PR.move(act, d, min(1.0, max(0.18, abs(rem) / 3.4)))
        time.sleep(0.12)
    return PM.read()["self"][0]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--us", default="-6,-4,-2,0,2,4,6")
    ap.add_argument("--reps", type=int, default=1)
    a = ap.parse_args()

    pid = R.pid()
    act = PR.act_client()
    print("[ringcal] pid=%s" % pid)
    P.set_switch(P.SW_ENEMY_ATK, False)     # 敌人不还手，保持木桩静止
    P.set_switch(P.SW_NO_REGEN, True)

    us = [float(x) for x in a.us.split(",") if x.strip()]
    pts = []            # (self_u, px, W)
    R.tap(*HUD_RESET, wait=1.6)             # 敌人回原位，之后全程不再动它
    time.sleep(0.6)
    for k in range(a.reps):
        order = us if k % 2 == 0 else list(reversed(us))
        for tgt in order:
            cur = go_u(act, tgt)
            time.sleep(0.30)
            px, py, W, Hh = ring_x()
            if px is None:
                print("  u=%6.2f  光环丢失，跳过" % cur)
                continue
            pts.append((cur, px, W))
            print("  u=%6.2f  px=%7.1f  (W=%d)  Δpx/中心=%+.1f"
                  % (cur, px, W, px - W / 2.0))

    if len(pts) < 4:
        print("[ringcal] 有效点太少（%d）" % len(pts))
        return
    # 同一 u 多次采样取中位，避免个别抖动
    byu = {}
    for u, px, W in pts:
        byu.setdefault(round(u, 1), []).append(px)
    pts = sorted((u, sorted(v)[len(v) // 2]) for u, v in byu.items())
    if len(pts) < 4:
        print("[ringcal] 去重后点太少（%d）" % len(pts))
        return

    n = float(len(pts))
    mu = sum(p[0] for p in pts) / n
    mp = sum(p[1] for p in pts) / n
    num = sum((u - mu) * (px - mp) for u, px in pts)
    den = sum((u - mu) ** 2 for u, px in pts)
    if abs(den) < 1e-9:
        print("[ringcal] u 全一样，无法拟合")
        return
    k = num / den                    # px per 身位（负值：我往 +u 走，敌人在屏幕上往左移）
    b = mp - k * mu
    ss_tot = sum((px - mp) ** 2 for _, px in pts)
    ss_res = sum((px - (b + k * u)) ** 2 for u, px in pts)
    r2 = 1.0 - ss_res / ss_tot if ss_tot > 0 else 0.0
    u_enemy = -b / k if abs(k) > 1e-9 else None    # px=0 时的 u（屏幕最左）— 仅供参考
    u_at_center = (1280.0 - b) / k if abs(k) > 1e-9 else None

    print("\n[ringcal] px = %.2f + (%.3f) * self_u" % (b, k))
    print("  |k| = %.2f px/身位    R^2 = %.4f    n = %d    RMS 残差 %.1f px"
          % (abs(k), r2, len(pts), math.sqrt(ss_res / n) if n else -1))
    print("  我方走到中心线时 u = %.2f" % u_at_center if u_at_center is not None else "")
    if abs(r2) < 0.85:
        print("  !! R^2 偏低 —— 相机可能变焦/旋转/跟随滞后，纯线性不成立")

    obj = {"pid": pid, "k_px_per_u": round(k, 4), "b": round(b, 3),
           "u_at_center": None if u_at_center is None else round(u_at_center, 3),
           "r2": round(r2, 4), "n": len(pts), "t": time.time()}
    try:
        old = json.load(open(OUT, encoding="utf-8"))
    except Exception:
        old = {}
    old.update(obj)
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    json.dump(old, open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("  → 写入 %s" % os.path.normpath(OUT))


if __name__ == "__main__":
    main()
