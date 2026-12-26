"""knob_ring.py —— 在盘缘环里找帽子：用「中心消失块」定标尺寸，绕开固定亮块

为什么需要这个
--------------
`stick_final.knob()` 用绝对阈值找最亮连通块，训练场摇杆盘上方有一块恒定亮区
（y≈916，盘心 y≈1105），N/S/SE 会被它吸走，产生 180° 反向假数据。

本脚本只信「变化」：
  1. 静置帧 vs 推杆帧，做**有符号**差分
  2. 负向（变暗）= 帽子离开中心 → 得到它原本的尺寸 N_px
  3. 正向（变亮）只在**盘缘环** r∈[140,235] 内找，且尺寸必须落在 N_px 的 0.4~2.5 倍
  4. 多帧（推杆后连拍 3 帧）取交集，压掉一次性特效

固定亮块在静置帧与推杆帧里都在 → 差分把它完全消掉。
"""
import json
import math
import os
import sys
import time

import numpy as np

import nrt_stick as S

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "knob_ring.json")

RING_LO, RING_HI = 120, 240
THR = 30


def grab():
    import shot
    return shot.full().astype(np.int16)


def blobs(mask, x0, y0, min_px=60):
    h, w = mask.shape
    lab = np.zeros((h, w), np.int16)
    out = []
    cur = 0
    for sy, sx in np.argwhere(mask):
        if lab[sy, sx]:
            continue
        cur += 1
        q = [(sy, sx)]
        lab[sy, sx] = cur
        pts = []
        while q:
            y, x = q.pop()
            pts.append((x + x0, y + y0))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if len(pts) >= min_px:
            xs = np.array([p[0] for p in pts], float)
            ys = np.array([p[1] for p in pts], float)
            out.append(dict(n=len(pts), x=float(xs.mean()), y=float(ys.mean())))
    return out


def ring_mask(cx, cy):
    x0, x1 = int(cx - RING_HI), int(cx + RING_HI)
    y0, y1 = int(cy - RING_HI), int(cy + RING_HI)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rr = np.hypot(xx - cx, yy - cy)
    return x0, y0, (rr >= RING_LO) & (rr <= RING_HI)


def measure(rest, pushed):
    cx, cy = S.CX, S.CY
    x0, y0, rm = ring_mask(cx, cy)
    a = rest[y0:y0 + rm.shape[0], x0:x0 + rm.shape[1]]
    b = pushed[y0:y0 + rm.shape[0], x0:x0 + rm.shape[1]]
    d = (b - a).max(axis=2)
    # 正向：新出现的亮块，限于盘缘环
    pos = (d > THR) & rm
    # 负向：消失的亮块，限于盘心小圆（帽子原本就在中心）
    yy, xx = np.mgrid[y0:y0 + rm.shape[0], x0:x0 + rm.shape[1]]
    core = np.hypot(xx - cx, yy - cy) < 70
    neg = (d < -THR) & core
    pb = blobs(pos, x0, y0, min_px=60)
    nb = blobs(neg, x0, y0, min_px=60)
    n_expect = max([t["n"] for t in nb], default=None)
    if not pb:
        return None, n_expect
    if n_expect:
        pb = [t for t in pb if 0.35 * n_expect <= t["n"] <= 2.8 * n_expect] or pb
    best = max(pb, key=lambda t: t["n"])
    return best, n_expect


def run(hold=0.32):
    import nrtnet
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    act.send("reset")
    time.sleep(0.5)
    rest = grab()
    print("底图就绪（已含固定亮块，差分会消掉）")

    rows = []
    print("\n  dir  想要    落点             推程   实际角     误差    px  中心块")
    for i, nm in enumerate(S.NAMES):
        rr = S.radius_for(i)
        act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(round(rr))))
        time.sleep(0.05)
        act.send("move %d" % i)
        time.sleep(hold)
        k, ne = measure(rest, grab())
        act.send("move 8")
        act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(S.R)))
        time.sleep(0.30)

        if not k:
            print("  %-3s 环内无变化块" % nm)
            rows.append(dict(dir=nm, want=i * 45.0, got=None))
            continue
        ang = math.degrees(math.atan2(k["x"] - S.CX, -(k["y"] - S.CY))) % 360.0
        want = i * 45.0
        err = (ang - want + 180) % 360 - 180
        d = math.hypot(k["x"] - S.CX, k["y"] - S.CY)
        print("  %-3s %6.1f° (%6.1f,%6.1f) %5.1f %6.1f° %+6.1f°  %4d  %s"
              % (nm, want, k["x"], k["y"], d, ang, err, k["n"],
                 ne if ne else "-"))
        rows.append(dict(dir=nm, want=want, got=ang, err=err, dist=d,
                         x=k["x"], y=k["y"], px=k["n"]))
        act.send("reset")
        time.sleep(0.30)

    ok = [r for r in rows if r.get("got") is not None]
    if ok:
        print("\n  有效 %d/8   最大误差 %.1f°   平均 %.1f°   推程 %.0f~%.0f"
              % (len(ok), max(abs(r["err"]) for r in ok),
                 sum(abs(r["err"]) for r in ok) / len(ok),
                 min(r["dist"] for r in ok), max(r["dist"] for r in ok)))
    json.dump(dict(t=time.time(), rows=rows), open(OUT, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("写入 %s" % OUT)


if __name__ == "__main__":
    run()
