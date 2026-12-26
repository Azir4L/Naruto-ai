"""强判据全段扫描：找一个 Q32.32 槽，满足「W 拖拽移位 ~-4 → E 拖拽回到原值」。

三次快照 A（静止）→ B（W 拖）→ C（E 拖回），要求：
  · |v| < 15 三次都成立
  · |B-A| ∈ [3.0, 5.0]
  · |C-A| < 1.2            ← 回到原处，这是排除计数器的关键
  · sign(B-A) 与 sign 方向一致（W 应为负）

用法：py -u _dbg_segscan3.py [ms]
"""
import sys
import time
import subprocess

import numpy as np

import nrtread as NR
import transform as TF

ADB = TF.ADB
PID = 3935


def maps():
    out = subprocess.run([ADB, "shell", "cat /proc/%d/maps" % PID],
                         timeout=60, capture_output=True)
    raw = out.stdout
    try:
        txt = raw.decode("utf-16")
    except Exception:
        txt = raw.decode("utf-8", "replace")
    segs = []
    for ln in txt.splitlines():
        parts = ln.split()
        if len(parts) < 5 or "rw-p" not in parts[1]:
            continue
        try:
            lo, hi = parts[0].split("-")
            lo, hi = int(lo, 16), int(hi, 16)
        except Exception:
            continue
        if hi - lo < (1 << 20):
            continue
        segs.append((lo, hi - lo))
    return segs


def drag(dx, dy=0, ms=1600):
    subprocess.run([ADB, "shell", "input", "swipe",
                    str(TF.STICK[0]), str(TF.STICK[1]),
                    str(TF.STICK[0] + dx), str(TF.STICK[1] + dy), str(ms)],
                   timeout=60, capture_output=True)
    time.sleep(0.6)


def read_seg(rd, lo, ln, chunk=4 << 20):
    buf = bytearray()
    off = 0
    while off < ln:
        n = min(chunk, ln - off)
        b, _ = rd.read_block(lo + off, n)
        if len(b) < n:
            b = b + b"\xff" * (n - len(b))
        buf.extend(b)
        off += n
    return bytes(buf)


def vals(buf):
    n = len(buf) // 16
    a = np.frombuffer(buf[:n * 16], dtype=np.int64).reshape(n, 2)
    return a[:, 0].astype(np.float64) / 4294967296.0


def snap(rd, segs):
    return [vals(read_seg(rd, lo, ln)) for lo, ln in segs]


def main():
    ms = int(sys.argv[1]) if len(sys.argv) > 1 else 1600
    rd = NR.open_reader()
    rd.set_pid(PID)
    segs = maps()
    print("segs %d %.1f MB" % (len(segs), sum(s[1] for s in segs) / 1048576.0))

    t0 = time.time()
    A = snap(rd, segs)
    print("A %.1fs" % (time.time() - t0))
    drag(-340, 0, ms)                       # W
    t0 = time.time()
    B = snap(rd, segs)
    print("B %.1fs" % (time.time() - t0))
    drag(340, 0, ms)                        # E 回原处
    t0 = time.time()
    C = snap(rd, segs)
    print("C %.1fs" % (time.time() - t0))

    cands = []
    for k, (lo, ln) in enumerate(segs):
        va, vb, vc = A[k], B[k], C[k]
        n = min(len(va), len(vb), len(vc))
        va, vb, vc = va[:n], vb[:n], vc[:n]
        ok = (np.isfinite(va) & np.isfinite(vb) & np.isfinite(vc)
              & (np.abs(va) < 15) & (np.abs(vb) < 15) & (np.abs(vc) < 15))
        d1 = vb - va
        d2 = vc - va
        m = ok & (d1 < -3.0) & (d1 > -5.0) & (np.abs(d2) < 1.2)
        for i in np.nonzero(m)[0]:
            cands.append((lo + int(i) * 16, float(va[i]), float(vb[i]),
                          float(vc[i])))
    print("== cands %d ==" % len(cands))
    for addr, a, b, c in cands[:40]:
        print("  %#x  %.4f -> %.4f -> %.4f" % (addr, a, b, c))
    rd.close()


if __name__ == "__main__":
    main()
