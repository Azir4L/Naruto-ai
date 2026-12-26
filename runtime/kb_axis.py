"""kb_axis.py —— 用内存坐标真值量测键盘 WASD 的真实世界走向

为什么用键盘而不是摇杆
----------------------
`nrtact.c` 的 `do_move()` 是离散 8 向：
    lx = cx + dx[dir]*r ;  ly = cy + dy[dir]*r      dx,dy ∈ {-1,0,1}
斜向 (1,1) 的向量长度是直向的 **1.414 倍**，且中心一旦与游戏真实盘心不符，
方向就被整体掰弯 —— 这就是「想走 W 却总偏一点」的两个根因，叠加后无解。

LDPlayer 的键位映射（kmp）由模拟器自己做摇杆向量合成与归一化，
WASD 对应上左下右，斜向是模拟器内部加权，不经过我们的硬编码。

本脚本的判据
------------
不靠截图、不靠颜色检测，直接用**内存里的世界坐标**：
  1. 长按复位（双方回初始位，等入场动画）
  2. 扫敌人所在匿名段，取站立带的 float32 三元组（候选集 A）
  3. 按一个方向键 0.7 s，再扫（候选集 B）
  4. 交集里位移干净的那个就是角色本体
  5. 世界位移向量 → 角度，与「键盘语义方向」对比

先把 W/A/S/D 四个基向量测出来，再测四个斜向，验证斜向长度是否等于直向
（若相等 → 模拟器归一化正确；若 1.414 倍 → 仍在走离散逻辑）。

用法
----
    py kb_axis.py                 # 测 WASD 四向
    py kb_axis.py --diag          # 加测 WD/WA/SD/SA
    py kb_axis.py --hold 0.8
"""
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

RESET_LONG = (1024, 88)
ENTRY_WAIT = 7.0          # 长按复位后入场动画


def long_reset(wait=ENTRY_WAIT):
    """长按顶栏复位 = 整局重开（我方也回初始位）"""
    R.su("input swipe %d %d %d %d 1200" % (RESET_LONG[0], RESET_LONG[1],
                                           RESET_LONG[0], RESET_LONG[1]))
    time.sleep(wait)


def seg_and_scan(rd, verbose=False):
    pf = N._pos_field()
    opp = N._addr(pf.get("opp_cur"))
    p = N.pid()
    segs = N.segs_with(p, opp) if opp else []
    if not segs:
        # 敌人地址失效 → 退回全进程大段（只取匿名 rw，>8MB）
        segs = []
        out = R.su("cat /proc/%d/maps" % p).stdout or ""
        for line in out.splitlines():
            q = line.split()
            if len(q) < 2 or "rw" not in q[1]:
                continue
            name = q[5] if len(q) > 5 else ""
            if name.startswith("/"):
                continue
            lo, hi = [int(v, 16) for v in q[0].split("-")]
            if hi - lo > 8 * 1024 * 1024:
                segs.append((lo, hi))
        segs = segs[:4]
    A = {}
    for lo, hi in segs:
        A.update(N.scan_range(rd, lo, hi))
    if verbose:
        print("    扫 %d 段 / %.1f MB -> %d 候选"
              % (len(segs), sum(h - l for l, h in segs) / 1048576.0, len(A)))
    return A


def press(keys, hold=0.7):
    for k in keys:
        K.down(k)
    time.sleep(hold)
    for k in reversed(keys):
        K.up(k)
    time.sleep(0.22)


def probe(rd, keys, hold=0.7, anchor=None, label=""):
    A = seg_and_scan(rd)
    press(keys, hold)
    B = seg_and_scan(rd)

    cands = []
    for a in set(A) & set(B):
        pa, pb = A[a], B[a]
        dx = pb[0] - pa[0]
        dy = pb[1] - pa[1]
        dz = pb[2] - pa[2]
        d = math.sqrt(dx * dx + dy * dy + dz * dz)
        if d < 0.12 or d > 6.0:
            continue
        if abs(dy) > 0.30:                 # 站立带内不应有大垂直位移
            continue
        cands.append((a, dx, dy, dz, d, pa, pb))
    if not cands:
        print("  %-4s 没有位移候选" % label)
        return None

    # 有 anchor 就用它；否则取位移最大的（角色本体单帧位移最大）
    if anchor is not None and anchor in [c[0] for c in cands]:
        c = [x for x in cands if x[0] == anchor][0]
    else:
        cands.sort(key=lambda t: -t[4])
        c = cands[0]
    a, dx, dy, dz, d, pa, pb = c
    ang = math.degrees(math.atan2(dx, -dz)) % 360.0     # 0=+z(北), 90=+x(东)
    print("  %-4s addr %#x  Δ(%+6.2f,%+5.2f,%+6.2f)  |Δ| %5.2f  ang %6.1f°  候选 %d"
          % (label, a, dx, dy, dz, d, ang, len(cands)))
    return dict(addr=a, dx=dx, dy=dy, dz=dz, d=d, ang=ang,
                from_=pa, to=pb, n=len(cands))


def main():
    hold = 0.7
    if "--hold" in sys.argv:
        hold = float(sys.argv[sys.argv.index("--hold") + 1])
    do_diag = "--diag" in sys.argv

    hwnd = K.focus()
    print("[kb] 雷电窗口 %s  前台=%s" % (hwnd, K.foreground()))

    rd = nrtread.Reader()
    long_reset()
    print("[kb] 长按复位完成，等 %.0fs 入场动画" % 0)

    # 基线：先扫一次，确定锚点（此时双方都在初始位）
    base = seg_and_scan(rd, verbose=True)

    print("\n== 基向量 ==")
    out = {}
    anchor = None
    for nm, keys in (("W", ("W",)), ("S", ("S",)), ("A", ("A",)), ("D", ("D",))):
        r = probe(rd, keys, hold=hold, anchor=anchor, label=nm)
        if r:
            out[nm] = r
            if anchor is None:
                anchor = r["addr"]
    print("     锚点 addr = %s" % ("%#x" % anchor if anchor else "N/A"))

    if do_diag:
        print("\n== 斜向（同时按两个键）==")
        for nm, keys in (("WD", ("W", "D")), ("WA", ("W", "A")),
                         ("SD", ("S", "D")), ("SA", ("S", "A"))):
            r = probe(rd, keys, hold=hold, anchor=anchor, label=nm)
            if r:
                out[nm] = r

    # 汇总：以 W 为参考，检验正交性与斜向长度
    print("\n== 汇总 ==")
    print("  key   |Δ|     角度")
    for nm in ("W", "A", "S", "D", "WD", "WA", "SD", "SA"):
        if nm in out:
            print("  %-4s %6.2f  %6.1f°" % (nm, out[nm]["d"], out[nm]["ang"]))

    if "W" in out and "WD" in out:
        print("\n  W→WD 夹角 %.1f°（理想 45°）" % ((out["WD"]["ang"] - out["W"]["ang"]) % 360))
        print("  |WD|/|W| = %.3f（理想 1.000；若 ≈1.414 说明仍在走离散 8 向）"
              % (out["WD"]["d"] / max(out["W"]["d"], 1e-6)))
    if "W" in out and "D" in out:
        print("  W→D 夹角 %.1f°（理想 90°）" % ((out["D"]["ang"] - out["W"]["ang"]) % 360))
        print("  |D|/|W| = %.3f（理想 1.000）"
              % (out["D"]["d"] / max(out["W"]["d"], 1e-6)))

    # 落盘
    import json
    p = os.path.join(HERE, "..", "models", "kb_axis.json")
    json.dump({k: {kk: (float(vv) if isinstance(vv, (int, float)) else
                        ("%#x" % vv if kk == "addr" else
                         [float(x) for x in vv] if isinstance(vv, tuple) else str(vv)))
                   for kk, vv in v.items()} for k, v in out.items()},
              open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n[kb] 写入 %s" % p)
    return 0


if __name__ == "__main__":
    sys.exit(main())
