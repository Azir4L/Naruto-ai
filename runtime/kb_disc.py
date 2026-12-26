"""kb_disc.py —— 量测 LDPlayer 键盘映射的摇杆落点（验证斜向是否归一化）

判据
----
LDPlayer 的 `ClassKeyboardDisc` 收到 WASD 后，会往 guest 写一个触摸点。
摇杆帽子就画在那个点上，所以「帽子质心 − 盘心」= **模拟器给游戏的精确向量**。
这比推理可靠：不需要角色坐标，也不受相机影响。

一次测完 8 个组合，给出：
  · 各方向的实测角度（与 45° 等分对比）
  · 各方向的推程长度（检验斜向是否 1.414 倍）

用法
----
    py kb_disc.py
"""
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import shot  # noqa: E402
import nrt_keys as K  # noqa: E402
import stick_kmp as SK  # noqa: E402

WIN = dict(x0=200, x1=720, y0=880, y1=1360)

CASES = [("W", ("W",), 0.0), ("WD", ("W", "D"), 45.0), ("D", ("D",), 90.0),
         ("SD", ("S", "D"), 135.0), ("S", ("S",), 180.0), ("SA", ("S", "A"), 225.0),
         ("A", ("A",), 270.0), ("WA", ("W", "A"), 315.0)]


def knob(im):
    x0, x1, y0, y1 = WIN["x0"], WIN["x1"], WIN["y0"], WIN["y1"]
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    m = g > 183
    if m.sum() < 900:
        return None
    h, w = m.shape
    lab = np.zeros((h, w), np.int16)
    best = None
    cur = 0
    for sy, sx in np.argwhere(m):
        if lab[sy, sx]:
            continue
        cur += 1
        q = [(sy, sx)]
        lab[sy, sx] = cur
        pts = []
        while q:
            y, x = q.pop()
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and m[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if 700 <= len(pts) <= 120000:
            if best is None or len(pts) > len(best):
                best = np.array(pts, dtype=np.float64)
    if best is None:
        return None
    return (float(best[:, 0].mean() + x0), float(best[:, 1].mean() + y0), len(best))


def median_im(n=3, gap=0.08):
    fs = []
    for i in range(n):
        fs.append(shot.full().astype(np.uint8))
        if i < n - 1:
            time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def main():
    hwnd = K.focus()
    print("[disc] 雷电窗口 %s" % hwnd)
    g = SK.kmp_disc()
    print("[disc] kmp 盘心 (%.1f, %.1f)  rx=%.1f ry=%.1f"
          % (g["cx"], g["cy"], g["rx"], g["ry"]))

    rest = knob(median_im(6))
    if not rest:
        print("!! 找不到回中帽子")
        return 1
    cx, cy = rest[0], rest[1]
    print("[disc] 回中帽心 (%.1f, %.1f)  n=%d   （与 kmp 差 %.1f, %.1f）"
          % (cx, cy, rest[2], cx - g["cx"], cy - g["cy"]))

    print("\n  key   期望角   实测角    误差     dx      dy    推程   归一化")
    rows = []
    for nm, keys, want in CASES:
        for k in keys:
            K.down(k)
        time.sleep(0.30)
        k = knob(median_im(3))
        for key in reversed(keys):
            K.up(key)
        time.sleep(0.16)
        if not k:
            print("  %-4s  测不到帽子" % nm)
            continue
        dx, dy = k[0] - cx, k[1] - cy
        mag = math.hypot(dx, dy)
        ang = math.degrees(math.atan2(dx, -dy)) % 360.0
        err = (ang - want + 180) % 360 - 180
        rows.append((nm, want, ang, err, dx, dy, mag))
        print("  %-4s %6.1f°  %6.1f°  %+6.1f°  %+6.1f  %+6.1f  %5.1f"
              % (nm, want, ang, err, dx, dy, mag))
    K.up("W"), K.up("A"), K.up("S"), K.up("D")

    if rows:
        straight = [r for r in rows if r[0] in ("W", "D", "S", "A")]
        diag = [r for r in rows if r[0] in ("WD", "SD", "SA", "WA")]
        mx = max(abs(r[3]) for r in rows)
        print("\n  最大方向误差 %.1f°" % mx)
        if straight and diag:
            ms = float(np.median([r[6] for r in straight]))
            md = float(np.median([r[6] for r in diag]))
            print("  直向推程中位 %.1f px   斜向推程中位 %.1f px   比值 %.3f"
                  % (ms, md, md / max(ms, 1e-9)))
            print("  → %s" % ("斜向被归一化（比值≈1.0，正确）"
                             if abs(md / ms - 1.0) < 0.15 else
                             "斜向未被归一化（比值≈1.414，仍会走偏）"
                             if abs(md / ms - 1.414) < 0.15 else
                             "比例异常，看具体数值"))
        p = os.path.join(HERE, "..", "models", "kb_disc.json")
        json.dump(dict(center=[cx, cy],
                       rows=[dict(key=r[0], want=r[1], got=r[2], err=r[3],
                                  dx=r[4], dy=r[5], mag=r[6]) for r in rows],
                       t=time.time()),
                  open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("  写入 %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
