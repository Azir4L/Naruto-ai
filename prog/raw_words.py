# -*- coding: utf-8 -*-
"""读若干地址的原始 8 字节字，并按 Q32.32 / float32 / float64 三种口径解读。

用法: cd runtime && py -u ../prog/raw_words.py <addr_hex>[,<addr_hex>...] [nwords]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD  # noqa: E402
import subprocess  # noqa: E402

ADB = MD.ADB
S = "emulator-5554"


def getpid():
    r = subprocess.run([ADB, "-s", S, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    addrs = [int(x, 16) for x in sys.argv[1].split(",") if x.strip()]
    n = int(sys.argv[2]) if len(sys.argv) > 2 else 6
    p = getpid()
    print("[pid] %d" % p)
    for a in addrs:
        base = a - 8
        b = MD.read(p, base, n * 8, gap=0.0)
        if not b or len(b) < n * 8:
            print("0x%x  <read fail %r>" % (a, len(b) if b else None))
            continue
        print("=== 0x%x (start 0x%x) ===" % (a, base))
        for k in range(n):
            off = k * 8
            q = struct.unpack_from("<q", b, off)[0]
            d = struct.unpack_from("<d", b, off)[0]
            f0, f1 = struct.unpack_from("<ff", b, off)
            print("   +0x%02x  q32=%12.5f  int64=%d  f64=%12.5f  f32=(%.4f, %.4f)"
                  % (off, q / float(1 << 32), q, d, f0, f1))


if __name__ == "__main__":
    main()
