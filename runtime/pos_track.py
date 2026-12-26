"""pos_track.py —— 稳健的角色坐标追踪（不依赖会漂移的绝对地址缓存）

为什么需要重做
--------------
长按复位 = **整局重开**，所有游戏对象重建，`models/pos_field.json` 里记的
地址立刻失效（实测从 0x780db7843158 变成一堆 `(-5.0, -2.71, -2.71)` 常量）。
单击复位才是「敌人回满血 + 回初始位，我方不动」。

而且「取位移最大」这种判据也不可靠：一次 192 MB 段扫下来有上万候选，
最大位移的可能是一块特效/计时器镜像。

本脚本的判据：**静置不变 + 移动改变 + 再静置又不变**（三重门）
  1. 静置 0.55 s，扫 A
  2. 静置 0.55 s，扫 B → 只留 A、B 内值几乎相同（< 0.03）的地址
  3. 按 W 0.70 s，扫 C → 只留位移 0.25~4.0 且 |Δy| < 0.35 的
  4. 静置 0.55 s，扫 D → 只留 C、D 内值与 C 几乎相同的
真角色会干净地通过四道；特效、计时器、UI 抖动会在某一道被筛掉。

用法
----
    py pos_track.py --find          # 找出我方坐标地址
    py pos_track.py --check         # 读缓存地址看是否还活着
    py pos_track.py --axis          # 用找到的地址测 WASD 四向 + 斜向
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

CACHE = os.path.join(HERE, "..", "models", "pos_track.json")
MIN_SEG = 8 * 1024 * 1024
MAX_SEGS = 3


def big_segs(min_bytes=MIN_SEG, limit=MAX_SEGS):
    """最大的若干匿名 rw 段（角色对象在 Dalvik/Unity 匿名堆里）"""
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


def scan(rd, segs):
    out = {}
    for lo, hi in segs:
        out.update(N.scan_range(rd, lo, hi))
    return out


def near(a, b, tol=0.03):
    return (abs(a[0] - b[0]) < tol and abs(a[1] - b[1]) < tol
            and abs(a[2] - b[2]) < tol)


def find(hold=0.70):
    hwnd = K.focus()
    print("[track] 雷电窗口 %s" % hwnd)
    rd = nrtread.open_reader()
    segs = big_segs()
    tot = sum(h - l for l, h in segs) / 1048576.0
    print("[track] 扫 %d 段 / %.1f MB" % (len(segs), tot))

    t0 = time.time()
    A = scan(rd, segs)
    print("[track] A %d 候选 (%.1fs)" % (len(A), time.time() - t0))
    time.sleep(0.55)
    B = scan(rd, segs)
    S = {a: B[a] for a in A if a in B and near(A[a], B[a])}
    print("[track] 静置不变 %d" % len(S))

    K.down("W")
    time.sleep(hold)
    K.up("W")
    time.sleep(0.28)
    C = scan(rd, segs)
    moved = {}
    for a, pa in S.items():
        if a not in C:
            continue
        pb = C[a]
        dx, dy, dz = pb[0] - pa[0], pb[1] - pa[1], pb[2] - pa[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if not (0.20 <= d <= 4.5):
            continue
        if abs(dy) > 0.35:
            continue
        if abs(pa[0]) > 20 or abs(pa[2]) > 20:
            continue
        moved[a] = (pa, pb, dx, dy, dz, d)
    print("[track] 按 W 有位移 %d" % len(moved))

    time.sleep(0.55)
    D = scan(rd, segs)
    good = {}
    for a, (pa, pb, dx, dy, dz, d) in moved.items():
        if a in D and near(pb, D[a], tol=0.05):
            good[a] = (pa, pb, dx, dy, dz, d)
    print("[track] 再静置仍稳 %d" % len(good))

    if not good:
        print("!! 三重门全灭")
        return None

    rows = sorted(good.items(), key=lambda kv: -kv[1][5])
    print("\n  地址                起点                 终点               |Δ|    角")
    for a, (pa, pb, dx, dy, dz, d) in rows[:12]:
        ang = math.degrees(math.atan2(dx, -dz)) % 360
        print("  %#014x (%6.2f,%5.2f,%6.2f) (%6.2f,%5.2f,%6.2f) %5.2f %6.1f°"
              % (a, pa[0], pa[1], pa[2], pb[0], pb[1], pb[2], d, ang))

    # 角色本体判据：起点终点都在场地盒内、站立带、位移量级合理
    ply = [r for r in rows
           if -9 < r[1][0][0] < 9 and -9 < r[1][1][0] < 9
           and -5 < r[1][0][2] < 5 and -5 < r[1][1][2] < 5
           and -2.3 < r[1][0][1] - 0 < -1.6]
    print("\n  场地盒内 %d 个" % len(ply))
    for a, (pa, pb, dx, dy, dz, d) in ply[:8]:
        print("  %#014x (%6.2f,%5.2f,%6.2f) -> (%6.2f,%5.2f,%6.2f)  |Δ| %.2f"
              % (a, pa[0], pa[1], pa[2], pb[0], pb[1], pb[2], d))

    if not ply:
        return None
    a, (pa, pb, dx, dy, dz, d) = ply[0]
    print("\n[track] 选定 self = %#x  当前 (%.2f, %.2f, %.2f)" % (a, pb[0], pb[1], pb[2]))
    json.dump(dict(self_addr="%#x" % a, pos=list(pb), pid=N.pid(), t=time.time(),
                   n=len(ply)),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[track] 写入 %s" % CACHE)
    return a, pb


def read(addr):
    rd = nrtread.open_reader()
    import struct
    b = rd.block_bin(addr, 12)
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def check():
    if not os.path.exists(CACHE):
        print("没有缓存，先跑 --find")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = int(d["self_addr"], 16)
    v = read(a)
    print("缓存 self=%#x pid=%s -> %s" % (a, d.get("pid"), v))
    if not v:
        return 1
    ok = all(abs(v[i] - d["pos"][i]) < 1.5 for i in range(3))
    print("  %s" % ("值仍在合理范围" if ok else "值已漂移（地址失效，重新 --find）"))
    return 0


def axis(diag=True, hold=0.70):
    if not os.path.exists(CACHE):
        print("没有缓存，先跑 --find")
        return 1
    a = int(json.load(open(CACHE, encoding="utf-8"))["self_addr"], 16)
    hwnd = K.focus()
    rd = nrtread.open_reader()
    print("[axis] self=%#x  窗口 %s" % (a, hwnd))

    cur = read(a)
    if not cur:
        print("!! 读不到，重新 --find")
        return 1
    print("[axis] 起点 (%.2f, %.2f, %.2f)" % cur)

    tests = [("W", ("W",)), ("S", ("S",)), ("A", ("A",)), ("D", ("D",))]
    if diag:
        tests += [("WD", ("W", "D")), ("WA", ("W", "A")),
                  ("SD", ("S", "D")), ("SA", ("S", "A"))]

    res = {}
    for nm, keys in tests:
        p0 = read(a)
        for k in keys:
            K.down(k)
        time.sleep(hold)
        for k in reversed(keys):
            K.up(k)
        time.sleep(0.26)
        p1 = read(a)
        if not p0 or not p1:
            print("  %-4s 读失败" % nm)
            continue
        dx, dy, dz = p1[0] - p0[0], p1[1] - p0[1], p1[2] - p0[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        ang = math.degrees(math.atan2(dx, -dz)) % 360
        res[nm] = dict(dx=dx, dy=dy, dz=dz, d=d, ang=ang, p0=p0, p1=p1)
        print("  %-4s Δ(%+6.2f,%+5.2f,%+6.2f)  |Δ| %5.2f  ang %6.1f°"
              % (nm, dx, dy, dz, d, ang))
        # 反向走回，避免出界
        for k in tuple(k for k in ("W", "A", "S", "D")
                       if k not in keys):
            pass

    print("\n== 正交性与斜向长度 ==")
    if "W" in res and "D" in res:
        print("  W→D   %.1f°（理想 90°）" % ((res["D"]["ang"] - res["W"]["ang"]) % 360))
        print("  |D|/|W| = %.3f（理想 1.000）"
              % (res["D"]["d"] / max(res["W"]["d"], 1e-9)))
    if "W" in res and "WD" in res:
        print("  W→WD  %.1f°（理想 45°）" % ((res["WD"]["ang"] - res["W"]["ang"]) % 360))
        print("  |WD|/|W| = %.3f（理想 1.000；≈1.414 说明仍在走离散 8 向）"
              % (res["WD"]["d"] / max(res["W"]["d"], 1e-9)))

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
        hold = 0.70
        if "--hold" in sys.argv:
            hold = float(sys.argv[sys.argv.index("--hold") + 1])
        sys.exit(axis(diag="--no-diag" not in sys.argv, hold=hold))
    else:
        print(__doc__)
