# -*- coding: utf-8 -*-
"""fs_probe.py —— 把 fs_find 命中的地址摊开看：它是不是活的 FighterState。

`fs_find.py` 用「hp==3105960 且 ±0x400 内有 mp==4 且 ±0x400 内有 cd==12.0f」
联合搜出 1 个地址（`0x7c0c83a8e1c8`）。现在要判定它是活的还是常量池：

  A) **结构体检**：把 ±0x300 按 int64/float32 双视图 dump 出来，人工看有没有
     一串像样的 FighterState（血量、mp、多个 CD、坐标、名字指针）。
  B) **时序**：连读 12 拍，看有没有哪个 4 字节 word 在变（活的每个 tick 都会动）。
  C) **因果**：打一发 skill1，看 cd 位是否从 12.0 掉下来。
"""

import argparse
import struct
import time

import nrtread as NR
import relaunch as R


def addr_of():
    return 0x7C0C83A8E1C8


def dumpr(rd, base, before, after):
    n = before + after
    buf = bytes(rd.block_bin(base - before, n))
    print("--- 0x%x 起 %d 字节（前 %d / 后 %d）---" % (base - before, n, before, after))
    for off in range(0, n, 16):
        chunk = buf[off:off + 16]
        i64 = struct.unpack("<qq", chunk)
        f32 = struct.unpack("<4f", chunk)
        print("  0x%x  %s  i64=%s  f32=%s"
              % (base - before + off,
                 " ".join("%02x" % b for b in chunk),
                 ",".join(str(x) for x in i64),
                 ",".join("%.4g" % x for x in f32)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default=None)
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--watch", type=int, default=0, help="连读多少拍看变化")
    ap.add_argument("--gap", type=float, default=0.25)
    a = ap.parse_args()

    A = int(a.addr, 16) if a.addr else addr_of()
    rd = NR.Reader()
    print("[fsp] pid =", R.pid(), " 地址 0x%x" % A)

    if a.dump:
        dumpr(rd, A, 0x100, 0x300)

    if a.watch:
        import nrtnet
        act = None
        prev = None
        print("\n[fsp] 连读 %d 拍（gap %.2fs），只看窗口内 4 字节 word 的变化：" % (a.watch, a.gap))
        changing = {}
        for k in range(a.watch):
            buf = bytes(rd.block_bin(A - 0x100, 0x400))
            if prev is not None:
                for off in range(0, len(buf) - 4 + 1, 4):
                    if buf[off:off + 4] != prev[off:off + 4]:
                        va = A - 0x100 + off
                        changing[va] = changing.get(va, 0) + 1
            prev = buf
            time.sleep(a.gap)
        print("  变过的 word 数 %d" % len(changing))
        for va, c in sorted(changing.items(), key=lambda t: -t[1])[:40]:
            off = va - A
            buf = bytes(rd.block_bin(va, 4))
            print("   0x%x (A%+#x) 变 %d/%d  f32=%.6g  i32=%d"
                  % (va, off, c, a.watch - 1,
                     struct.unpack("<f", buf)[0], struct.unpack("<i", buf)[0]))
    rd.close()


if __name__ == "__main__":
    main()
