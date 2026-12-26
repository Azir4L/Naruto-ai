# -*- coding: utf-8 -*-
"""三段式 Q32.32 坐标定位（纯 dd 通道，不碰 process_vm_readv，不招 TP）。

原理：真正的角色坐标必须满足
    走开 (A->B) 位移大，走回 (A->C) 位移≈0
瞬态缓冲区 / 动画 / 粒子 不满足这个「可逆性」判据。

流程：
    1. 扫 A（全量 dd 通道，Q32.32 stride16 三元组）
    2. 自动挑一个「真能走」的方向（帧差验证）
    3. 走 sec 秒 -> 扫 B
    4. 反向走回 sec 秒 -> 扫 C
    5. 报告 dxz(A,B)>min_move 且 dxz(A,C)<max_back 的地址

用法（在 runtime/ 下）:
    py -u ../prog/qs_tri.py <pid> [--sec 2.5] [--min-move 0.6] [--max-back 0.35]
"""
import json
import os
import subprocess
import sys
import time

import numpy as np
from PIL import Image

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import klass_rebase as KR  # noqa: E402
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"
CH = 8 * 1048576
SC = float(1 << 32)
CAP = os.path.join(HERE, "..", ".cap")

FLIP = {0: 2, 1: 3, 2: 0, 3: 1, 4: 6, 5: 7, 6: 4, 7: 5}


def arg(name, d):
    if name in sys.argv:
        i = sys.argv.index(name)
        if i + 1 < len(sys.argv):
            return type(d)(sys.argv[i + 1])
    return d


def sh(cmd, t=60):
    r = subprocess.run([ADB, "-s", SER, "shell", cmd], capture_output=True, timeout=t)
    return (r.stdout or b"").decode("utf-8", "replace")


def grab(path):
    sh("screencap -p /data/local/tmp/_q.png")
    subprocess.run([ADB, "-s", SER, "pull", "/data/local/tmp/_q.png", path],
                   capture_output=True, timeout=60)
    return np.asarray(Image.open(path).convert("L"), dtype=np.float32)


def fdiff(a, b):
    return float(np.abs(a[::4, ::4] - b[::4, ::4]).mean())


def scan(pid, budget=2700.0, ax=14.0, ay=8.0, az=14.0):
    rows = KR.maps_rows(pid)
    segs = [(lo, hi) for lo, hi, perm, name in rows
            if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)]
    segs.sort()
    t0 = time.time()
    d = {}
    used = 0.0
    for lo, hi in segs:
        if used > budget:
            break
        a = lo
        while a < hi:
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if b:
                nn = len(b) // 8
                if nn >= 8:
                    arr = np.frombuffer(b[:nn * 8], dtype="<i8")
                    is1 = (arr == 1)
                    if is1.any():
                        ok = is1[:-4] & is1[2:-2] & is1[4:]
                        idx = np.where(ok)[0]
                        if len(idx):
                            idx = idx[(idx >= 1) & (idx + 5 < nn)]
                            if len(idx):
                                x = arr[idx - 1] / SC
                                y = arr[idx + 1] / SC
                                z = arr[idx + 3] / SC
                                m = ((np.abs(x) < ax) & (np.abs(y) < ay) & (np.abs(z) < az)
                                     & ~((np.abs(x) < 1e-6) & (np.abs(z) < 1e-6)))
                                for k in np.where(m)[0].tolist():
                                    d[a + int(idx[k]) * 8] = (float(x[k]), float(y[k]), float(z[k]))
            a += n
            used += n / 1048576.0
    print("    scan %d pts / %.0f MB / %.0fs" % (len(d), used, time.time() - t0), flush=True)
    return d


def best_dir(act):
    """挑一个帧差最大的方向（说明真在走）"""
    A = grab(os.path.join(CAP, "_q0.png"))
    res = []
    for d in (6, 2, 4, 0):
        act.send("reset")
        time.sleep(0.3)
        act.send("move %d" % d)
        time.sleep(0.9)
        B = grab(os.path.join(CAP, "_q1.png"))
        act.send("move 8")
        time.sleep(0.5)
        act.send("reset")
        time.sleep(0.2)
        res.append((fdiff(A, B), d))
    res.sort(reverse=True)
    print("    dir 帧差 %s" % [(d, round(v, 2)) for v, d in res], flush=True)
    return res[0][1], res[0][0]


def walk(act, d, sec):
    act.send("reset")
    time.sleep(0.3)
    act.send("move %d" % d)
    time.sleep(sec)
    act.send("move 8")
    time.sleep(0.9)
    act.send("reset")
    time.sleep(0.3)


def main():
    pid = int(sys.argv[1])
    sec = arg("--sec", 2.5)
    min_move = arg("--min-move", 0.6)
    max_back = arg("--max-back", 0.35)
    print("[pid] %d  sec=%.1f  min_move=%.2f  max_back=%.2f" % (pid, sec, min_move, max_back), flush=True)

    act = nrtnet.ActClient()
    print("[A] 扫第一遍", flush=True)
    A = scan(pid)
    if not MD.alive(pid):
        print("[dead] 扫描后进程消失")
        return

    d, fd = best_dir(act)
    print("[dir] 选 %d (帧差 %.2f)" % (d, fd), flush=True)

    print("[走] dir %d %.1fs" % (d, sec), flush=True)
    walk(act, d, sec)
    print("[B] 扫第二遍", flush=True)
    B = scan(pid)
    if not MD.alive(pid):
        print("[dead] 第二遍后进程消失")
        return

    print("[走回] dir %d %.1fs" % (FLIP[d], sec), flush=True)
    walk(act, FLIP[d], sec)
    print("[C] 扫第三遍", flush=True)
    C = scan(pid)
    act.close()

    keys = set(A) & set(B) & set(C)
    print("[common] %d" % len(keys), flush=True)

    # 纯 A->B 位移 top（不要求走回），用来抓「自己不动但对方动」的地址
    abl = []
    for k in keys:
        a, b = A[k], B[k]
        mv = ((b[0] - a[0]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
        if mv > 0.15:
            bk = ((C[k][0] - a[0]) ** 2 + (C[k][2] - a[2]) ** 2) ** 0.5
            abl.append((mv, bk, k, a, b, C[k]))
    abl.sort(reverse=True)
    print("=== A->B 位移 > 0.15 的地址 %d 个 (top 30) ===" % len(abl), flush=True)
    for mv, bk, k, a, b, c in abl[:30]:
        print("  0x%x  move=%.3f back=%.3f  A=(%.3f,%.3f,%.3f) B=(%.3f,%.3f,%.3f) C=(%.3f,%.3f,%.3f)"
              % (k, mv, bk, a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]), flush=True)

    rows = []
    for k in keys:
        a, b, c = A[k], B[k], C[k]
        mv = ((b[0] - a[0]) ** 2 + (b[2] - a[2]) ** 2) ** 0.5
        bk = ((c[0] - a[0]) ** 2 + (c[2] - a[2]) ** 2) ** 0.5
        if mv > min_move and bk < max_back:
            rows.append((mv, bk, k, a, b, c))
    rows.sort(reverse=True)
    print("=== 可逆位移候选 %d 个 ===" % len(rows), flush=True)
    for mv, bk, k, a, b, c in rows[:40]:
        print("  0x%x  move=%.3f back=%.3f  A=(%.3f,%.3f,%.3f) B=(%.3f,%.3f,%.3f) C=(%.3f,%.3f,%.3f)"
              % (k, mv, bk, a[0], a[1], a[2], b[0], b[1], b[2], c[0], c[1], c[2]), flush=True)

    json.dump({"pid": pid, "dir": d, "sec": sec,
               "hits": [{"addr": "0x%x" % k, "move": mv, "back": bk,
                         "A": a, "B": b, "C": c} for mv, bk, k, a, b, c in rows]},
              open(os.path.join(CAP, "qs_tri.json"), "w", encoding="utf-8"), indent=0)
    print("[done] -> .cap/qs_tri.json", flush=True)


if __name__ == "__main__":
    main()
