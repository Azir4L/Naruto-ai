"""stick_v2.py —— 用「差帧」量摇杆真实落点，绕开固定亮块干扰。

背景：训练场摇杆盘上方有一块恒定亮区，`stick_final.knob()` 的绝对阈值法
在 S/SE 两个方向会被它吸走，算出 180° 的反向假数据。本脚本的做法：
静置多帧取中位数 = 底图（含那块固定亮块），推杆后再取一帧相减，
差集里只剩下「帽子离开中心 → 到达新位置」的痕迹，取离盘心最远的连通块
即为帽子当前位置。
"""
import json
import math
import os
import time

import numpy as np

import nrt_stick as S

HERE = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(HERE, "..", "models", "stick_v2.json")


def _grab():
    import shot
    return shot.full().astype(np.uint8)


def median_frame(n=4, gap=0.06):
    fs = [_grab() for _ in range(n)]
    for i in range(n - 1):
        time.sleep(gap)
    return np.median(np.stack(fs), axis=0).astype(np.uint8)


def _blobs(mask, x0, y0, min_px=120):
    """极简连通块（4 邻），返回 [(n, cx, cy)]"""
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
            pts.append((x, y))
            for dy in (-1, 0, 1):
                for dx in (-1, 0, 1):
                    ny, nx = y + dy, x + dx
                    if 0 <= ny < h and 0 <= nx < w and mask[ny, nx] and not lab[ny, nx]:
                        lab[ny, nx] = cur
                        q.append((ny, nx))
        if len(pts) >= min_px:
            xs = np.array([p[0] for p in pts], dtype=np.float64) + x0
            ys = np.array([p[1] for p in pts], dtype=np.float64) + y0
            out.append((len(pts), float(xs.mean()), float(ys.mean())))
    return out


def knob_diff(rest, pushed, cx=S.CX, cy=S.CY, rad=250, thr=26):
    """差帧找帽子：返回 (x, y) 或 None"""
    x0, x1 = int(cx - rad), int(cx + rad)
    y0, y1 = int(cy - rad), int(cy + rad)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(pushed.shape[1], x1), min(pushed.shape[0], y1)
    a = rest[y0:y1, x0:x1].astype(np.int16)
    b = pushed[y0:y1, x0:x1].astype(np.int16)
    d = np.abs(b - a).max(axis=2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    rr = (xx - cx) ** 2 + (yy - cy) ** 2
    m = (d > thr) & (rr < rad * rad)
    bs = _blobs(m, x0, y0, min_px=90)
    if not bs:
        return None
    # 帽子被推到盘缘：取离盘心最远的那块
    far = max(bs, key=lambda t: (t[1] - cx) ** 2 + (t[2] - cy) ** 2)
    return far[1], far[2], far[0]


def angle(x, y, cx=S.CX, cy=S.CY):
    return math.degrees(math.atan2(x - cx, -(y - cy))) % 360.0


def run(channel="stick", hold=0.32):
    import nrtnet
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    act.send("reset")
    time.sleep(0.5)
    rest = median_frame(4)
    print("底图取 4 帧完成")

    rows = []
    for i, nm in enumerate(S.NAMES):
        # 推杆
        if channel == "stick":
            rr = S.radius_for(i)
            act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(round(rr))))
            time.sleep(0.05)
            act.send("move %d" % i)
        else:
            import nrt_keys as K
            K.focus()
            for k in K.DIR_KEYS[i]:
                K.down(k)
        time.sleep(hold)
        pushed = _grab()
        # 松开
        if channel == "stick":
            act.send("move 8")
            act.send("setstick %d %d %d" % (int(S.CX), int(S.CY), int(S.R)))
        else:
            for k in K.DIR_KEYS[i]:
                K.up(k)
        time.sleep(0.30)

        k = knob_diff(rest, pushed)
        if not k:
            print("  %-3s 无差帧峰值" % nm)
            rows.append(dict(dir=nm, want=i * 45.0, got=None))
            continue
        x, y, npx = k
        a = angle(x, y)
        want = i * 45.0
        err = (a - want + 180) % 360 - 180
        d = math.hypot(x - S.CX, y - S.CY)
        print("  %-3s 想要%6.1f°  落点(%6.1f,%6.1f) 推程%5.1f 实际%6.1f° 误差%+6.1f°  px=%d"
              % (nm, want, x, y, d, a, err, npx))
        rows.append(dict(dir=nm, want=want, got=a, err=err, dist=d,
                         x=x, y=y, px=npx))

    ok = [r for r in rows if r.get("got") is not None]
    if ok:
        worst = max(abs(r["err"]) for r in ok)
        print("\n  有效方向 %d/8   最大误差 %.1f°   平均绝对误差 %.1f°"
              % (len(ok), worst, sum(abs(r["err"]) for r in ok) / len(ok)))
    json.dump(dict(channel=channel, t=time.time(), rows=rows),
              open(OUT, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("写入 %s" % OUT)
    return rows


if __name__ == "__main__":
    import sys
    ch = "keys" if "--keys" in sys.argv else "stick"
    run(channel=ch)
