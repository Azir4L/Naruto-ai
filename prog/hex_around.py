# -*- coding: utf-8 -*-
"""看某地址附近的原始字节：按 Q32.32 stride16 与 float32 两种口径解析。

用法: cd runtime && py -u ../prog/hex_around.py <addr_hex> [before] [after]
"""
import os
import struct
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD  # noqa: E402

ADB = MD.ADB
S = "emulator-5554"


def pid():
    import subprocess
    r = subprocess.run([ADB, "-s", S, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    addr = int(sys.argv[1], 16)
    before = int(sys.argv[2], 0) if len(sys.argv) > 2 else 0x40
    after = int(sys.argv[3], 0) if len(sys.argv) > 3 else 0x120
    p = pid()
    base = addr - before
    b = MD.read(p, base, before + after, gap=0.0)
    print("[pid %d] read %d bytes @0x%x" % (p, len(b) if b else -1, base))
    if not b:
        return
    sc = float(1 << 32)
    print("--- Q32.32 stride16 (value = int64/2^32, next 8B should be 1) ---")
    for off in range(0, len(b) - 32, 16):
        v = struct.unpack_from("<q", b, off)[0]
        fl = struct.unpack_from("<q", b, off + 8)[0]
        mark = " <==" if base + off == addr else ""
        print("  0x%x  %12.5f  flag=%d%s" % (base + off, v / sc, fl, mark))
    print("--- float32 (每 4 字节) ---")
    for off in range(0, len(b) - 4, 4):
        f = struct.unpack_from("<f", b, off)[0]
        if abs(f) > 1e-6 and abs(f) < 1e6:
            print("  0x%x  %12.5f" % (base + off, f))


if __name__ == "__main__":
    main()
