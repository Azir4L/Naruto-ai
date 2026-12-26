"""KHTransform 全量 +0x80 差分（打印最大位移，不设阈值），看现在到底有没有活体。

历史失败都发生在「阈值 0.3~1.5 过滤后 0 命中」，但没打印过实际分布，
所以分不清「所有 transform 都不动」还是「动了但没到阈值」。

用法：py -u _dbg_tfmax.py [dx dy]
"""
import subprocess
import sys
import time

import nrtread as NR
import transform as TF

ADB = TF.ADB
PID = 3935
Q = 4294967296.0


def pos(rd, t):
    b = rd.block_bin(t + TF.TF_POS, 48)
    if not b or len(b) < 48:
        return None
    import struct
    return tuple(struct.unpack_from("<q", b, 16 * k)[0] / Q for k in range(3))


def snap(rd, tfs):
    out = {}
    for t in tfs:
        p = pos(rd, t)
        if p:
            out[t] = p
    return out


def drag(dx, dy=0, ms=1600):
    subprocess.run([ADB, "shell", "input", "swipe", "460", "1055",
                    str(460 + dx), str(1055 + dy), str(ms)],
                   capture_output=True, timeout=60)
    time.sleep(0.6)


def main():
    dx = int(sys.argv[1]) if len(sys.argv) > 1 else 0
    dy = int(sys.argv[2]) if len(sys.argv) > 2 else 340
    rd = NR.open_reader()
    rd.set_pid(PID)
    tfs = TF._tf_all(rd)
    print("tfs %d  drag dx=%d dy=%d" % (len(tfs), dx, dy))
    A = snap(rd, tfs)
    drag(dx, dy)
    B = snap(rd, tfs)
    rows = []
    for t in A:
        if t not in B:
            continue
        d = max(abs(A[t][i] - B[t][i]) for i in range(3))
        rows.append((d, t, A[t], B[t]))
    rows.sort(reverse=True)
    for d, t, a, b in rows[:10]:
        print("  %#x  d=%.4f  (%.3f,%.3f,%.3f) -> (%.3f,%.3f,%.3f)"
              % (t, d, a[0], a[1], a[2], b[0], b[1], b[2]))
    print("max d = %.4f" % (rows[0][0] if rows else -1))
    rd.close()


if __name__ == "__main__":
    main()
