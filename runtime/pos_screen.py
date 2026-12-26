"""pos_screen.py —— 用「W 与 D 必须走不同世界轴」筛出真正的角色 Transform

为什么上一个地址是错的
----------------------
`pos_quat.py --find` 选中的 `0x780dba8a2c60` 虽随 W 移动，但：
  · 站立带对不上（读到 y=-0.82 / -1.89，而角色站立恒 y≈-2.0）
  · W、A、D 三个键全都只改 x（A 为 −x、W 为 +x）
正交的两个键不可能走同一条世界轴 → 那是**相机/场景根节点**，不是角色。

本脚本的筛选（一次扫描 + 两次按键，覆盖全部候选）
  1. 四元数签名扫，且 **严格站立带 y ∈ (−2.12, −1.88)**
  2. 按 W 1.0 s → 再扫，记每个候选的 ΔW
  3. 按 D 1.0 s → 再扫，记每个候选的 ΔD
  4. 留下同时满足：
       |ΔW| ∈ [0.3, 6]、|ΔD| ∈ [0.3, 6]
       ΔW 与 ΔD 的夹角 > 60°          ← 正交键必须走不同轴
       y 全程留在站立带
真角色唯一通过；相机（同轴）、特效、戳记全被筛掉。

用法
----
    py pos_screen.py               # 筛选并写 models/pos_screen.json
    py pos_screen.py --show        # 只打印当前缓存
"""
import json
import math
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread  # noqa: E402
import nrt_keys as K  # noqa: E402
import pos_near as N  # noqa: E402
import pos_quat as Q  # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_screen.json")
YBAND = (-2.12, -1.88)


def press(keys, hold=1.0):
    for k in keys:
        K.down(k)
    time.sleep(hold)
    for k in reversed(keys):
        K.up(k)
    time.sleep(0.30)


def ang_of(d):
    return math.degrees(math.atan2(d[0], -d[2])) % 360.0


def mag(d):
    return math.sqrt(d[0] ** 2 + d[1] ** 2 + d[2] ** 2)


def scan_strict(rd, segs):
    """四元数签名 + 严格站立带"""
    out = {}
    for lo, hi in segs:
        cur = lo
        while cur < hi:
            n = min(Q.MAXB, hi - cur)
            try:
                buf = rd.block_bin(cur, n)
            except Exception:
                cur += n
                continue
            if not buf or len(buf) < 120:
                cur += n
                continue
            a = np.frombuffer(buf[:len(buf) // 4 * 4], dtype="<f4")
            if a.size < 30:
                cur += n
                continue
            q0, q1, q2, q3 = a[:-9], a[1:-8], a[2:-7], a[3:-6]
            px, py, pz = a[4:-5], a[5:-4], a[6:-3]
            qn = q0 * q0 + q1 * q1 + q2 * q2 + q3 * q3
            m = ((np.abs(qn - 1.0) < 0.05)
                 & (py > YBAND[0]) & (py < YBAND[1])
                 & (px > -12.0) & (px < 12.0)
                 & (pz > -8.0) & (pz < 8.0))
            for i in np.nonzero(m)[0]:
                out[cur + (int(i) + 4) * 4] = (float(px[i]), float(py[i]), float(pz[i]))
            cur += n
            time.sleep(0.002)
    return out


def screen():
    hwnd = K.focus()
    print("[screen] 雷电窗口 %s" % hwnd)
    rd = nrtread.open_reader()
    segs = Q.big_segs()
    print("[screen] 扫 %d 段 / %.1f MB   站立带 y∈(%.2f,%.2f)"
          % (len(segs), sum(h - l for l, h in segs) / 1048576.0, YBAND[0], YBAND[1]))

    t0 = time.time()
    A = scan_strict(rd, segs)
    print("[screen] A %d 个候选 (%.1fs)" % (len(A), time.time() - t0))

    press(("W",), 1.0)
    B = scan_strict(rd, segs)
    print("[screen] 按 W 后 %d 个" % len(B))

    press(("D",), 1.0)
    C = scan_strict(rd, segs)
    print("[screen] 按 D 后 %d 个" % len(C))

    rows = []
    for a in set(A) & set(B) & set(C):
        pa, pb, pc = A[a], B[a], C[a]
        dW = tuple(pb[i] - pa[i] for i in range(3))
        dD = tuple(pc[i] - pb[i] for i in range(3))
        mw, md = mag(dW), mag(dD)
        if not (0.30 <= mw <= 6.0 and 0.30 <= md <= 6.0):
            continue
        # 水平分量为主（不能是纯竖直）
        if abs(dW[1]) > 0.5 * mw or abs(dD[1]) > 0.5 * md:
            continue
        a1, a2 = ang_of(dW), ang_of(dD)
        sep = abs((a2 - a1 + 180) % 360 - 180)
        rows.append(dict(addr=a, pa=pa, pb=pb, pc=pc,
                         dW=dW, dD=dD, mw=mw, md=md,
                         aW=a1, aD=a2, sep=sep))
    rows.sort(key=lambda r: -r["sep"])
    print("\n[screen] 正交通过 %d 个" % len(rows))
    print("  地址                |ΔW|  角W     |ΔD|  角D    夹角   位置")
    for r in rows[:12]:
        print("  %#016x  %5.2f %6.1f°  %5.2f %6.1f°  %5.1f°  (%5.2f,%5.2f,%5.2f)"
              % (r["addr"], r["mw"], r["aW"], r["md"], r["aD"], r["sep"],
                 r["pc"][0], r["pc"][1], r["pc"][2]))

    good = [r for r in rows if r["sep"] > 60.0]
    if not good:
        print("\n!! 没有同时满足两个正交键的候选")
        return None

    if len(good) > 1:
        print("\n[screen] %d 个都满足，取位移最接近等速的（正交键应同速）" % len(good))
        good.sort(key=lambda r: abs(r["mw"] - r["md"]))
    best = good[0]
    print("\n[screen] 选定 self = %#x" % best["addr"])
    print("         当前 (%5.2f, %5.2f, %5.2f)" % tuple(best["pc"]))
    print("         W→ %5.2f @ %6.1f°    D→ %5.2f @ %6.1f°    夹角 %.1f°"
          % (best["mw"], best["aW"], best["md"], best["aD"], best["sep"]))

    json.dump(dict(pos_addr="%#x" % best["addr"], pos=list(best["pc"]),
                   dW=list(best["dW"]), dD=list(best["dD"]),
                   angW=best["aW"], angD=best["aD"], sep=best["sep"],
                   pid=N.pid(), t=time.time(), n=len(rows)),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[screen] 写入 %s" % CACHE)
    return best


def show():
    if not os.path.exists(CACHE):
        print("先跑 py pos_screen.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = int(d["pos_addr"], 16)
    v = Q.rd3(a)
    print("pos_addr=%#x  pid=%s" % (a, d.get("pid")))
    print("  当前 %s" % (v,))
    print("  记录 dW=%s (%.1f°)  dD=%s (%.1f°)  夹角 %.1f°"
          % (d["dW"], d["angW"], d["dD"], d["angD"], d["sep"]))
    if v:
        ok = all(abs(v[i] - d["pos"][i]) < 3.0 for i in range(3))
        print("  %s" % ("地址仍有效" if ok else "已漂移，重新跑 pos_screen.py"))
    return 0


if __name__ == "__main__":
    if "--show" in sys.argv:
        sys.exit(show())
    screen()
