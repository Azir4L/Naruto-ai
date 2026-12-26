# -*- coding: utf-8 -*-
"""打印窗口内每一个 stride16 槽（含 flag!=1 的），用于看清整块结构。

用法（runtime/ 下）:
    py -u ../prog/q32_map.py <addr_hex> [before] [after] [--f32]
    --f32 额外把每个槽的 8 字节值按 float32 解读（低 4 字节 / 高 4 字节）
"""
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import mem_dd as MD  # noqa: E402

SC = float(1 << 32)


def ipid():
    import subprocess
    r = subprocess.run(["D:/leidian/LDPlayer14/adb.exe", "-s", "emulator-5554",
                        "shell", "pidof com.tencent.KiHan"], capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def main():
    a = int(sys.argv[1], 16)
    nums = [x for x in sys.argv[2:] if not x.startswith("--")]
    before = int(nums[0], 0) if len(nums) > 0 else 0x80
    after = int(nums[1], 0) if len(nums) > 1 else 0x200
    want_f32 = "--f32" in sys.argv
    pid = ipid()
    start = (a - before) & ~0xf
    n = before + after
    b = MD.read(pid, start, n, gap=0.0)
    if not b or len(b) < n:
        print("[err] read failed %d/%d" % (len(b or b""), n))
        return
    print("[pid %d] map 0x%x..0x%x step 16" % (pid, start, start + n))
    print(" idx  addr              flag  q32value         f32lo     f32hi")
    for i, off in enumerate(range(0, n - 15, 16)):
        v, f = struct.unpack_from("<qq", b, off)
        q = v / SC
        f1, f2 = struct.unpack_from("<ff", b, off)
        mark = "*" if f == 1 else " "
        line = "%4d %s0x%x  %d  %16.6f" % (i, mark, start + off, f, q)
        if want_f32:
            line += "  %10.4f %10.4f" % (f1, f2)
        print(line)
    print("[flag==1] %d / %d" % (sum(1 for off in range(0, n - 15, 16)
                                     if struct.unpack_from("<q", b, off + 8)[0] == 1), n // 16))


if __name__ == "__main__":
    main()
