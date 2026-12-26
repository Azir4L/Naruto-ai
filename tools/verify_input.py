#!/usr/bin/env python
"""
verify_input.py — 判定注入是否真的进了游戏

做法：设备侧用 nrtcap 连续抓 160x90 帧流（含时间戳），PC 侧解析 bin，
在指定时间窗内比较帧差异，输出每个区域的像素变化量。

  py verify_input.py cap.bin            # 打印全局帧差曲线
  py verify_input.py cap.bin --json     # 机器可读

bin 格式（nrtcap 输出）：[u32 magic][u32 w][u32 h][u32 c] + N*([u64 ts_us][w*h*c RGB])
"""
import json
import struct
import sys

import numpy as np


def read_cap(path):
    with open(path, "rb") as f:
        raw = f.read()
    magic, w, h, c = struct.unpack_from("<IIII", raw, 0)
    if magic != 0x4E525431:
        raise SystemExit(f"bad magic 0x{magic:08x}")
    off = 16
    fsz = 8 + w * h * c
    frames, ts = [], []
    while off + fsz <= len(raw):
        (t,) = struct.unpack_from("<Q", raw, off)
        ts.append(t)
        frames.append(np.frombuffer(raw, np.uint8, w * h * c, off + 8).reshape(h, w, c))
        off += fsz
    return np.array(frames), np.array(ts), w, h


def main():
    path = sys.argv[1]
    frames, ts, w, h = read_cap(path)
    if len(frames) < 2:
        print(f"frames={len(frames)} 太少")
        return
    t0 = ts[0]
    diffs = []
    for i in range(1, len(frames)):
        d = np.abs(frames[i].astype(np.int16) - frames[i - 1].astype(np.int16))
        diffs.append(float(d.mean()))
    diffs = np.array(diffs)
    secs = (ts - t0) / 1e6

    print(f"frames={len(frames)} size={w}x{h} dur={secs[-1]:.2f}s fps={len(frames)/secs[-1]:.1f}")
    print("idx  t(s)   meandiff")
    for i in range(len(diffs)):
        bar = "#" * min(40, int(diffs[i] * 4))
        print(f"{i+1:3d} {secs[i+1]:6.2f}  {diffs[i]:7.3f} {bar}")
    print()
    print(f"mean={diffs.mean():.3f} max={diffs.max():.3f} at t={secs[int(diffs.argmax())+1]:.2f}s")

    # 全局帧与首帧的差异，用来看"是否发生了持续状态变化"
    base = frames[0].astype(np.int16)
    to_base = np.array([float(np.abs(f.astype(np.int16) - base).mean()) for f in frames])
    print(f"vs-frame0: mean={to_base.mean():.3f} last={to_base[-1]:.3f}")

    if "--json" in sys.argv:
        print(json.dumps({
            "frames": len(frames), "dur": float(secs[-1]),
            "fps": float(len(frames) / secs[-1]),
            "diffs": [round(float(x), 4) for x in diffs],
            "vs_base": [round(float(x), 4) for x in to_base],
        }))

    # 保存首末帧 PNG 便于肉眼核对
    try:
        from PIL import Image
        Image.fromarray(frames[0]).resize((w * 4, h * 4), Image.NEAREST).save("frame0.png")
        Image.fromarray(frames[-1]).resize((w * 4, h * 4), Image.NEAREST).save("frameN.png")
        print("wrote frame0.png / frameN.png")
    except ImportError:
        pass


if __name__ == "__main__":
    main()
