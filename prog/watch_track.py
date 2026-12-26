# -*- coding: utf-8 -*-
"""观战（精彩战报回放）模式下的 sig9 候选判活。

sig9.py 在观战中扫出 6 个命中。这个脚本对每个命中反复读 9 槽，
按 A/B 的振幅判断谁在动 —— 观战对局在播放，双方角色应当持续变化，
而 UI/缓存对象是静止的。

用法:
    cd runtime
    py -u ../prog/watch_track.py <pid> <sig9.json> [frames] [interval]
"""
import json
import os
import struct
import sys
import time

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "runtime"))
import mem_dd as MD  # noqa: E402

SC = float(1 << 32)


def slots(b):
    """144 字节 -> 9 个 (val, flag)"""
    out = []
    for k in range(9):
        v, f = struct.unpack_from("<qi", b, 16 * k)
        out.append((v / SC, f))
    return out


def main():
    pid = int(sys.argv[1])
    src = sys.argv[2]
    frames = int(sys.argv[3]) if len(sys.argv) > 3 else 24
    gap = float(sys.argv[4]) if len(sys.argv) > 4 else 0.25

    d = json.load(open(src, encoding="utf-8"))
    pts = [p[0] for p in d["pts"]]
    print("[watch] %d 个候选 pid=%d frames=%d gap=%.2f" % (len(pts), pid, frames, gap), flush=True)

    hist = {h: [] for h in pts}
    for t in range(frames):
        for h in pts:
            b = MD.read(pid, h, 144, gap=0.0)
            if not b or len(b) < 144:
                hist[h].append(None)
                continue
            s = slots(b)
            hist[h].append((s[0][0], s[1][0], s[2][0], s[0][1], s[1][1], s[2][1]))
        time.sleep(gap)
    if not MD.alive(pid):
        print("[dead] 进程消失", flush=True)

    rows = []
    for h in pts:
        vs = [v for v in hist[h] if v]
        if len(vs) < 3:
            rows.append((h, 0.0, 0.0, 0.0, 0, None, None))
            continue
        ax = [v[0] for v in vs]
        ay = [v[1] for v in vs]
        az = [v[2] for v in vs]
        amp = max(max(ax) - min(ax), max(ay) - min(ay), max(az) - min(az))
        fl = sum(1 for v in vs if v[3] == 1 and v[4] == 1 and v[5] == 1)
        rows.append((h, amp, max(ax) - min(ax), max(az) - min(az), fl, vs[0], vs[-1]))

    rows.sort(key=lambda r: -r[1])
    print("\n[结果] 按振幅排序（A=x, B=y/z）", flush=True)
    for h, amp, ampx, ampz, fl, first, last in rows:
        print("  0x%012x  amp=%7.4f  dA=%7.4f  dB=%7.4f  flags_ok=%d/%d"
              % (h, amp, ampx, ampz, fl, len([v for v in hist[h] if v])), flush=True)
        if first:
            print("       first A=%8.4f B=%8.4f   last A=%8.4f B=%8.4f"
                  % (first[0], first[1], last[0], last[1]), flush=True)

    live = [r for r in rows if r[1] > 0.05]
    print("\n[判活] 振幅 >0.05 的候选 %d 个" % len(live), flush=True)
    for r in live:
        print("  LIVE 0x%012x amp=%.4f" % (r[0], r[1]), flush=True)


if __name__ == "__main__":
    main()
