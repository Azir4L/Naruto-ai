"""stick_verify.py —— 摇杆方向误差的前/后对比（唯一权威测量）

判据：**摇杆帽子被渲染到哪里**。帽子跟随手指，所以帽心 − 盘心 = 游戏收到的
触点方向。帽子是盘内最亮的连通圆块（box≈148x148），可用阈值稳定分离。

用法
----
    py stick_verify.py                       # 用当前生效参数测
    py stick_verify.py --set 437 1100 135    # 先下发 setstick 再测
"""
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrtnet  # noqa: E402

NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]

WIN = dict(x0=210, x1=790, y0=880, y1=1420)
REST = (436.0, 1100.0)          # 回中帽子质心（多次实测稳定值）
SEARCH = 230.0                  # 以 REST 为圆心搜帽子


def _biggest(mask):
    h, w = mask.shape
    lab = np.zeros((h, w), np.int16)
    best = None
    cur = 0
    for yy, xx in np.argwhere(mask):
        if lab[yy, xx]:
            continue
        cur += 1
        q = [(yy, xx)]
        lab[yy, xx] = cur
        pts = []
        while q:
            y, x = q.pop()
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if 2000 <= len(pts) <= 120000:
            if best is None or len(pts) > len(best):
                best = np.array(pts, dtype=np.float64)
    return best


def knob(im):
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    near = ((xx - REST[0]) ** 2 + (yy - REST[1]) ** 2) < SEARCH ** 2
    m = (g > 183) & near
    if m.sum() < 1500:
        return None
    b = _biggest(m)
    if b is None:
        return None
    return float(b[:, 0].mean() + x0), float(b[:, 1].mean() + y0), len(b)


def median_im(n=3, gap=0.09):
    fs = []
    for i in range(n):
        fs.append(shot.full().astype(np.uint8))
        if i < n - 1:
            time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def measure(act, setp=None, label=""):
    act.send("reset")
    time.sleep(0.45)
    if setp:
        act.send("setstick %d %d %d" % setp)
        time.sleep(0.35)

    rest = knob(median_im(5))
    if rest is None:
        print("!! 找不到回中帽子")
        return None
    cx, cy = rest[0], rest[1]
    print("\n=== %s ===" % label)
    print("生效参数 %s" % ("(%.0f, %.0f, %d)" % (setp[0], setp[1], setp[2]) if setp else "出厂默认 400,1120,150"))
    print("回中帽心 (%.1f, %.1f)  ← 这就是游戏认定的盘心" % (cx, cy))

    print("\n  dir   触点(logical)     帽子位置           推程   实测角   期望    误差")
    errs, mags = [], []
    for i, nm in enumerate(NAMES):
        act.send("move %d" % i)
        time.sleep(0.18)
        k = knob(median_im(3))
        act.send("move 8")
        time.sleep(0.12)
        if not k:
            print("  %-3s  测不到帽子" % nm)
            continue
        vx, vy = k[0] - cx, k[1] - cy
        mag = math.hypot(vx, vy)
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        errs.append(err)
        mags.append(mag)
        print("  %-3s (%5.1f,%5.1f)  (%7.1f,%7.1f)  %5.1f  %6.1f° %6.1f°  %+6.1f°"
              % (nm, k[0], k[1], k[0], k[1], mag, ang, want, err))
    act.send("reset")
    if errs:
        print("  → 平均|误差| %.1f°   最大|误差| %.1f°   推程 %.1f~%.1f px"
              % (sum(abs(e) for e in errs) / len(errs), max(abs(e) for e in errs),
                 min(mags), max(mags)))
    return dict(cx=cx, cy=cy, errs=errs, mags=mags)


def main():
    act = nrtnet.ActClient()
    before = measure(act, None, "修正前（出厂默认）")

    if before:
        r = float(np.median(before["mags"])) if before["mags"] else 135.0
        rad = int(round(min(r, 140)))
        setp = (int(round(before["cx"])), int(round(before["cy"])), rad)
        after = measure(act, setp, "修正后")

        if before["errs"] and after and after["errs"]:
            b = max(abs(e) for e in before["errs"])
            a = max(abs(e) for e in after["errs"])
            print("\n[结论] 最大方向误差 %.1f° → %.1f°" % (b, a))

        import json
        p = os.path.join(HERE, "..", "models", "stick_cal.json")
        json.dump(dict(cx=setp[0], cy=setp[1], r=setp[2],
                       before=dict(cx=before["cx"], cy=before["cy"],
                                   errs=before["errs"], mags=before["mags"]),
                       after=dict(cx=after["cx"], cy=after["cy"],
                                  errs=after["errs"], mags=after["mags"]) if after else None,
                       t=time.time()),
                  open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("[结论] setstick %d %d %d  已写入 %s" % (setp[0], setp[1], setp[2], p))
    return 0


if __name__ == "__main__":
    sys.exit(main())
