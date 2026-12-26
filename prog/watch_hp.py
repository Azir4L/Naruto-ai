# -*- coding: utf-8 -*-
"""回放播放中：追踪「可能是 fighter table」的两张表的血量字段是否变化。

probe_hp_loose 在观战下找到 2 张候选表（0x0F8=124238 / 0x100=256 / max==HP_FULL）。
观战里对局在播放、双方在掉血 —— 若这两张表里有任何一张的 hp 在动，
就说明观战确实实例化了 fighter，可以重新标定。

用法:
    cd runtime
    py -u ../prog/watch_hp.py <pid> <frames> [interval]
"""
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD  # noqa: E402

CANDS = [0x7c58eb3256e0, 0x7c58ee47b420]
OFFS = [0x0F0, 0x0F8, 0x100, 0x108, 0x110, 0x118, 0x120, 0x128]


def main():
    pid = int(sys.argv[1])
    frames = int(sys.argv[2]) if len(sys.argv) > 2 else 24
    gap = float(sys.argv[3]) if len(sys.argv) > 3 else 0.4

    hist = {h: [] for h in CANDS}
    for t in range(frames):
        for h in CANDS:
            b = MD.read(pid, h, 0x140, gap=0.0)
            if not b or len(b) < 0x140:
                hist[h].append(None)
                continue
            row = []
            for off in OFFS:
                row.append(struct.unpack_from("<i", b, off)[0])
            hist[h].append(row)
        time.sleep(gap)
    if not MD.alive(pid):
        print("[dead] 进程消失", flush=True)

    for h in CANDS:
        vs = [v for v in hist[h] if v]
        print("\n=== 0x%x  (%d/%d 帧读到) ===" % (h, len(vs), frames), flush=True)
        for k, off in enumerate(OFFS):
            col = [v[k] for v in vs]
            uniq = sorted(set(col))
            tag = "变化!" if len(uniq) > 1 else "  恒 "
            print("  off 0x%03x %s  n_uniq=%-3d  首=%d 末=%d  %s"
                  % (off, tag, len(uniq), col[0], col[-1],
                     str(uniq[:6]) if len(uniq) <= 6 else ""), flush=True)


if __name__ == "__main__":
    main()
