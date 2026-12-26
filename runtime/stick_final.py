"""stick_final.py —— 定案：修正中心 + 按方向补偿半径，实测 8 向落点

根因（全部可算，不是玄学）
==========================
`nrtact.c` 写死：
    int nrt_stick_cx = 400, nrt_stick_cy = 1120, nrt_stick_r = 150;
    lx = cx + dx[dir]*r ;  ly = cy + dy[dir]*r      dx,dy ∈ {-1,0,+1}

而游戏摇杆的真实几何在键位文件里（权威）：
    D:\\leidian\\LDPlayer14\\vms\\customizeConfigs\\com.tencent.KiHan_2560x1440(火影).kmp
    {"class":"ClassKeyboardDisc","data":{"type":1,
        "origin":{"x":1709,"y":7672},"radius":772,
        "leftKey":65,"upKey":87,"rightKey":68,"downKey":83}}
    10000 归一化 → 中心 (437.5, 1104.8)，圆盘半径 ≈195 px（实测 bbox 199×190，圆形）

误差 1：中心错了 (37.5, −15.2) px
    触点方向 = 触点 − 真中心。中心偏一点，每个方向都被整体旋一个固定角度：
        N  偏 −15.6°      S  偏 +12.8°      SE 偏 +10.8°     NW 偏 −9.3°
        E  偏  +7.7°      NE 偏  −5.1°      W  偏  −4.6°     SW 偏  +3.6°
    这就是「想走 N 却总往西偏一点」的来源 —— 偏多少、往哪偏，都是确定的。

误差 2：斜向向量长 1.414 倍
    (1,−1)*150 的模是 212，直向只有 150。圆盘半径 195，所以：
        直向推程 150/195 = 77%  → 没推到顶，速度只有 77%
        斜向推程 212        → 早就顶到 195，速度 100%
    结果：斜着走比直着走快 30%，且直向永远吃不满行程。

修法（不必重编译 nrtact）
    `setstick` 是运行时命令，可以按方向改半径：
        直向  r = 195          推到盘缘 = 满行程
        斜向  r = 195/√2 = 138 推到盘缘 = 满行程，方向严格 45°
    两者落点都在盘缘同一半径上 → 8 个方向**同速、同角**。

用法
----
    py stick_final.py            # 只打印理论表
    py stick_final.py --verify   # 逐方向 setstick + 测落点
    py stick_final.py --check    # 读上次验证结果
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
import nrtnet  # noqa: E402
import stick_kmp as SK  # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "stick_final.json")

DX = [0, 1, 1, 1, 0, -1, -1, -1]
DY = [-1, -1, 0, 1, 1, 1, 0, -1]
STRAIGHT = {0, 2, 4, 6}

# 权威几何（kmp + 实测 bbox）
CX, CY, R = 437.5, 1104.8, 195.0
SQ2 = math.sqrt(2.0)

# 帽子搜索窗（以盘心为圆心，略大于盘半径，防止帽子被推到边缘裁掉）
SEARCH_R = 235


def radius_for(direction):
    """直向吃满盘半径，斜向除以 √2 让合成向量也刚好落在盘缘"""
    return R if direction in STRAIGHT else R / SQ2


def touch(direction, cx=CX, cy=CY, rr=R):
    """按 do_move 的离散表算触点，但半径可按方向给"""
    return cx + DX[direction] * rr, cy + DY[direction] * rr


def theory(cx=CX, cy=CY, per_dir=True):
    print("\n理论表（盘心 %.1f, %.1f  盘半径 %.0f）" % (cx, cy, R))
    print("  dir  想要     触点              推程    占盘缘   实际角    误差")
    rows = []
    for i in range(8):
        rr = radius_for(i) if per_dir else R
        px, py = touch(i, cx, cy, rr)
        vx, vy = px - cx, py - cy
        d = math.hypot(vx, vy)
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        err = (ang - i * 45.0 + 180) % 360 - 180
        rows.append((i, SK.NAMES[i], px, py, d, d / R, ang, err))
        print("  %-3s %6.1f° (%6.1f,%6.1f) %6.1f  %5.0f%%  %6.1f°  %+6.1f°"
              % (SK.NAMES[i], i * 45.0, px, py, d, min(100, d / R * 100), ang, err))
    print("  → 最大方向误差 %.2f°  推程全部 %.0f%% = 同速"
          % (max(abs(r[7]) for r in rows),
             round(100 * min(r[5] for r in rows))))
    return rows


def knob(im, cx=CX, cy=CY, rad=SEARCH_R):
    """盘心附近最亮的圆形连通块（帽子）"""
    x0, x1 = int(cx - rad), int(cx + rad)
    y0, y1 = int(cy - rad), int(cy + rad)
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(im.shape[1], x1), min(im.shape[0], y1)
    roi = im[y0:y1, x0:x1].astype(np.int16)
    g = roi.mean(axis=2)
    yy, xx = np.mgrid[y0:y1, x0:x1]
    inside = ((xx - cx) ** 2 + (yy - cy) ** 2) < rad * rad
    m = (g > 178) & inside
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
        if 600 <= len(pts) <= 60000:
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


def verify():
    act = nrtnet.ActClient()
    act.send("reset")
    time.sleep(0.45)
    rest = knob(median_im(6))
    if not rest:
        print("!! 找不到回中帽子")
        return None
    cx, cy = rest[0], rest[1]
    print("\n[verify] 回中帽心 (%.1f, %.1f)  ← 实际盘心（kmp 记 %.1f, %.1f，差 %.1f, %.1f）"
          % (cx, cy, CX, CY, cx - CX, cy - CY))

    print("\n  dir  想要     触点              实测落点           推程   占盘缘  实际角    误差")
    rows = []
    for i in range(8):
        rr = radius_for(i)
        px, py = touch(i, cx, cy, rr)
        act.send("setstick %d %d %d" % (int(round(cx)), int(round(cy)), int(round(rr))))
        time.sleep(0.10)
        act.send("move %d" % i)
        time.sleep(0.22)
        k = knob(median_im(3), cx, cy)
        act.send("move 8")
        time.sleep(0.12)
        want = i * 45.0
        if not k:
            print("  %-3s %6.1f° (%6.1f,%6.1f)  测不到帽子" % (SK.NAMES[i], want, px, py))
            continue
        vx, vy = k[0] - cx, k[1] - cy
        d = math.hypot(vx, vy)
        ang = math.degrees(math.atan2(vx, -vy)) % 360.0
        err = (ang - want + 180) % 360 - 180
        rows.append((i, SK.NAMES[i], px, py, k[0], k[1], d, d / R, ang, err))
        print("  %-3s %6.1f° (%6.1f,%6.1f) (%6.1f,%6.1f) %6.1f  %5.0f%%  %6.1f°  %+6.1f°"
              % (SK.NAMES[i], want, px, py, k[0], k[1], d,
                 min(100, d / R * 100), ang, err))
    act.send("setstick %d %d %d" % (int(round(cx)), int(round(cy)), int(round(R))))
    act.send("reset")

    if rows:
        me = max(abs(r[9]) for r in rows)
        dd = [r[6] for r in rows]
        print("\n  → 最大方向误差 %.1f°   推程 %.1f ~ %.1f px（离散 %.1f）"
              % (me, min(dd), max(dd), max(dd) - min(dd)))
        d = dict(center=[cx, cy], R=R,
                 rows=[dict(dir=r[1], want=r[2] if False else r[1],
                            got=r[8], err=r[9], mag=r[6]) for r in rows],
                 max_err=me, t=time.time())
        json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        print("  写入 %s" % CACHE)
    return rows


def check():
    if not os.path.exists(CACHE):
        print("先跑 --verify")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    print("盘心 %s  半径 %.0f  最大方向误差 %.1f°"
          % (d["center"], d["R"], d["max_err"]))
    for r in d["rows"]:
        print("  %-3s 实测 %6.1f°  误差 %+6.1f°  推程 %5.1f"
              % (r["dir"], r["got"], r["err"], r["mag"]))
    return 0


if __name__ == "__main__":
    if "--verify" in sys.argv:
        verify()
    elif "--check" in sys.argv:
        sys.exit(check())
    else:
        theory()
        print("\n补充：现役参数（437,1105,195 直通）下的方向虽然准，但斜向会顶到盘缘，"
                "直向只有 77% 行程 —— 用 radius_for() 按方向给半径才是同速。")
        for i in (0, 1):
            rr = radius_for(i)
            px, py = touch(i, CX, CY, rr)
            print("  %-3s r=%.0f → (%6.1f,%6.1f)  推程 %.1f"
                  % (SK.NAMES[i], rr, px, py, math.hypot(px - CX, py - CY)))
