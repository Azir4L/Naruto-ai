"""pos_quat.py —— 按 Unity Transform 结构签名定位角色（最强判据，一次到底）

签名
----
Unity 的 Transform 在内存里是连续布局：
    [0x00] Quaternion q  (4 × f32, |q| ≈ 1)
    [0x10] Vector3  pos  (3 × f32)      ← 位置在这里
    [0x1C] Vector3  scale(3 × f32, ≈1)
所以按 4 字节步长滑窗，同时满足：
    |Σq² − 1| < 0.06            （单位四元数，极罕见）
    py ∈ [-2.7, -1.4]           （站立高度带，实测 y≈-2.0）
    px ∈ [-12, 12], pz ∈ [-8, 8]（场地盒）
    scale 各分量 ∈ [0.02, 40]
就是候选。这比「按值搜」稳得多，也不依赖地址缓存。

验证
----
候选通常只有个位数。然后按 W 0.8 s，重扫一次：
  · 位移 0.3~4.0 的那个 = 我方角色
  · 不动的 = 相机/场景锚点

用法
----
    py pos_quat.py --find
    py pos_quat.py --check
    py pos_quat.py --axis        # 用找到的地址实测 WASD/斜向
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
import relaunch as R  # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_quat.json")
MIN_SEG = 8 * 1024 * 1024
MAX_SEGS = 3
MAXB = 256 * 1024


def big_segs(min_bytes=MIN_SEG, limit=MAX_SEGS):
    p = N.pid()
    out = R.su("cat /proc/%d/maps" % p).stdout or ""
    rows = []
    for line in out.splitlines():
        q = line.split()
        if len(q) < 2 or "rw" not in q[1]:
            continue
        name = q[5] if len(q) > 5 else ""
        if name.startswith("/") and ".so" not in name:
            continue
        if any(k in name for k in ("dalvik", "jit", "gralloc", "ashmem", "memfd",
                                   "EGL", "vdso", "vvar", "[stack]")):
            continue
        try:
            lo, hi = [int(v, 16) for v in q[0].split("-")]
        except Exception:
            continue
        if hi - lo < min_bytes:
            continue
        rows.append((lo, hi))
    rows.sort(key=lambda r: -(r[1] - r[0]))
    return rows[:limit]


def scan_quat(rd, segs, verbose=False):
    """返回 [(pos_addr, (px,py,pz), |q|, scale)] —— pos_addr 是位置三元组的地址"""
    out = []
    for lo, hi in segs:
        cur = lo
        while cur < hi:
            n = min(MAXB, hi - cur)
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
            # 滑窗：q at i..i+3, pos at i+4..i+6, scale at i+7..i+9
            q0, q1, q2, q3 = a[:-9], a[1:-8], a[2:-7], a[3:-6]
            px, py, pz = a[4:-5], a[5:-4], a[6:-3]
            s0, s1, s2 = a[7:-2], a[8:-1], a[9:]
            qn = q0 * q0 + q1 * q1 + q2 * q2 + q3 * q3
            m = ((np.abs(qn - 1.0) < 0.06)
                 & (py > -2.70) & (py < -1.40)
                 & (px > -12.0) & (px < 12.0)
                 & (pz > -8.0) & (pz < 8.0)
                 & (np.abs(s0) > 0.02) & (np.abs(s0) < 40.0)
                 & (np.abs(s1) > 0.02) & (np.abs(s1) < 40.0)
                 & (np.abs(s2) > 0.02) & (np.abs(s2) < 40.0))
            for i in np.nonzero(m)[0]:
                out.append(((cur + (int(i) + 4) * 4),
                            (float(px[i]), float(py[i]), float(pz[i])),
                            float(qn[i]),
                            (float(s0[i]), float(s1[i]), float(s2[i]))))
            cur += n
            time.sleep(0.002)
    if verbose:
        print("    候选 %d" % len(out))
    return out


def dedupe(cands, gap=0x40):
    """同一对象可能有多个对齐命中，按地址邻近合并"""
    cands = sorted(cands, key=lambda c: c[0])
    out = []
    for c in cands:
        if out and c[0] - out[-1][0] < gap and \
                abs(c[1][0] - out[-1][1][0]) < 0.01 and \
                abs(c[1][2] - out[-1][1][2]) < 0.01:
            continue
        out.append(c)
    return out


def press(keys, hold=0.80):
    for k in keys:
        K.down(k)
    time.sleep(hold)
    for k in reversed(keys):
        K.up(k)
    time.sleep(0.28)


def find():
    hwnd = K.focus()
    print("[quat] 雷电窗口 %s" % hwnd)
    rd = nrtread.open_reader()
    segs = big_segs()
    print("[quat] 扫 %d 段 / %.1f MB" % (len(segs),
                                        sum(h - l for l, h in segs) / 1048576.0))
    t0 = time.time()
    A = dedupe(scan_quat(rd, segs, verbose=True))
    print("[quat] A %d 个唯一候选 (%.1fs)" % (len(A), time.time() - t0))
    if not A:
        print("!! 没有四元数签名候选")
        return None
    for a, p, qn, sc in A[:20]:
        print("   %#014x  pos(%6.2f,%5.2f,%6.2f)  |q| %.3f  scale(%.2f,%.2f,%.2f)"
              % (a, p[0], p[1], p[2], qn, sc[0], sc[1], sc[2]))

    press(("W",), hold=0.85)
    B = dedupe(scan_quat(rd, segs))
    print("\n[quat] 按 W 后 %d 个" % len(B))
    bmap = {a: p for a, p, _q, _s in B}

    moved = []
    for a, p, _q, _s in A:
        if a not in bmap:
            continue
        q = bmap[a]
        d = math.sqrt((q[0] - p[0]) ** 2 + (q[1] - p[1]) ** 2 + (q[2] - p[2]) ** 2)
        if 0.25 <= d <= 5.0:
            moved.append((a, p, q, d))
    moved.sort(key=lambda t: -t[3])
    print("[quat] 有位移 %d" % len(moved))
    for a, p, q, d in moved[:10]:
        ang = math.degrees(math.atan2(q[0] - p[0], -(q[2] - p[2]))) % 360
        print("   %#014x (%6.2f,%5.2f,%6.2f) -> (%6.2f,%5.2f,%6.2f)  |Δ|%.2f  ang %.1f°"
              % (a, p[0], p[1], p[2], q[0], q[1], q[2], d, ang))

    if not moved:
        print("!! 没有候选随 W 移动")
        return None

    a, p, q, d = moved[0]
    print("\n[quat] 选定 self(quat) = %#x   pos_addr=%#x  当前 (%.2f,%.2f,%.2f)"
          % (a - 0x10, a, q[0], q[1], q[2]))
    json.dump(dict(quat_addr="%#x" % (a - 0x10), pos_addr="%#x" % a,
                   pos=list(q), pid=N.pid(), t=time.time(), n=len(moved)),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[quat] 写入 %s" % CACHE)
    return a, q


def rd3(addr):
    import struct
    rd = nrtread.open_reader()
    try:
        b = rd.block_bin(addr, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def check():
    if not os.path.exists(CACHE):
        print("先跑 --find")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = int(d["pos_addr"], 16)
    v = rd3(a)
    print("pos_addr=%#x pid=%s -> %s" % (a, d.get("pid"), v))
    if v:
        near = all(abs(v[i] - d["pos"][i]) < 3.0 for i in range(3))
        print("  %s" % ("仍在合理范围" if near else "已漂移，重新 --find"))
    return 0


def axis(diag=True, hold=0.80):
    if not os.path.exists(CACHE):
        print("先跑 --find")
        return 1
    a = int(json.load(open(CACHE, encoding="utf-8"))["pos_addr"], 16)
    K.focus()
    print("[axis] pos_addr=%#x" % a)
    p = rd3(a)
    if not p:
        print("!! 读不到")
        return 1
    print("[axis] 起点 (%.2f, %.2f, %.2f)" % p)

    tests = [("W", ("W",)), ("S", ("S",)), ("A", ("A",)), ("D", ("D",))]
    if diag:
        tests += [("WD", ("W", "D")), ("WA", ("W", "A")),
                  ("SD", ("S", "D")), ("SA", ("S", "A"))]
    res = {}
    for nm, keys in tests:
        p0 = rd3(a)
        press(keys, hold)
        p1 = rd3(a)
        if not p0 or not p1:
            print("  %-4s 读失败" % nm)
            continue
        dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        ang = math.degrees(math.atan2(dx, -dz)) % 360
        res[nm] = dict(dx=dx, dy=dy, dz=dz, d=d, ang=ang, p0=p0, p1=p1)
        print("  %-4s Δ(%+6.2f,%+5.2f,%+6.2f)  |Δ| %5.2f  ang %6.1f°"
              % (nm, dx, dy, dz, d, ang))
    print("\n== 关系 ==")
    if "W" in res and "D" in res:
        print("  W→D  %.1f°（理想 90°）" % ((res["D"]["ang"] - res["W"]["ang"]) % 360))
    if "W" in res and "WD" in res:
        print("  W→WD %.1f°（理想 45°）" % ((res["WD"]["ang"] - res["W"]["ang"]) % 360))
        print("  |WD|/|W| = %.3f（理想 1.000）"
              % (res["WD"]["d"] / max(res["W"]["d"], 1e-9)))
    if "W" in res and "A" in res:
        print("  W→A  %.1f°（理想 270°）" % ((res["A"]["ang"] - res["W"]["ang"]) % 360))
    if "W" in res and "S" in res:
        print("  W→S  %.1f°（理想 180°）" % ((res["S"]["ang"] - res["W"]["ang"]) % 360))
    p = os.path.join(HERE, "..", "models", "kb_axis.json")
    json.dump({k: {kk: (list(vv) if isinstance(vv, tuple) else float(vv))
                   for kk, vv in v.items()} for k, v in res.items()},
              open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[axis] 写入 %s" % p)
    return 0


if __name__ == "__main__":
    if "--find" in sys.argv:
        find()
    elif "--check" in sys.argv:
        sys.exit(check())
    elif "--axis" in sys.argv:
        hold = 0.80
        if "--hold" in sys.argv:
            hold = float(sys.argv[sys.argv.index("--hold") + 1])
        sys.exit(axis(diag="--no-diag" not in sys.argv, hold=hold))
    else:
        print(__doc__)
