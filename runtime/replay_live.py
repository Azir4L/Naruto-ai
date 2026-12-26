"""回放播放时在内存里找解码后的逐帧输入数组。

思路与找血量/坐标一致：**因果锚点**，而不是猜结构。

回放播放（GameRecord 回放）会把 f1 的压缩字节解成运行时数组，
常见形态是二选一（或同时存在）：
  A) 两组平行数组： buttons[k] (int8/int32) + arg[k] (int16/int32)
  B) 逐帧结构体： [buttons, arg, frame_idx, ...] * N

判据（全部要满足，缺一不可）：
  1. **长度对得上**：数组元素数 ≈ 该回合帧数 f2（±20%）
  2. **值域对得上**：buttons ∈ 0..255（8 种值），arg ∈ -32768..32767 但集中在 ±0x400
  3. **形状对得上**：按 f3 03 段统计出的 8 种按钮码必须被这套数组覆盖
  4. **因果**：暂停/继续回放时这份数组不变（它是整段的），但**读指针**会变

实现：给定 pid，扫匿名 rw 段，找「连续 N 个元素都在值域内、且熵足够低
（重复率高）且长度匹配」的窗口。

用法：
  py -u replay_live.py --scan --frames 1630
  py -u replay_live.py --scan --frames 1630 --elem i8
  py -u replay_live.py --dump 0xADDR --frames 1630 --elem i8
"""
import argparse
import os
import struct
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread as NR                       # noqa: E402
import proto_find as PD                    # noqa: E402

# 半径参数（与设备侧 nrtread 的 MAXB 一致）
CHUNK = 256 * 1024
MIN_MB = 4.0
MAX_SEGS = 60


def segs(rd, min_mb=MIN_MB):
    """匿名可写大段。PF.segs 返回 [(lo, hi)]。"""
    out = []
    for lo, hi in PD.segs(min_mb=min_mb):
        out.append((lo, hi, (hi - lo) / 1048576.0))
    out.sort(key=lambda x: -x[2])
    return out[:MAX_SEGS]


def read_seg(rd, lo, hi):
    """分块读整段。返回 bytes（读不全就返回已读部分）。"""
    buf = bytearray()
    a = lo
    while a < hi:
        n = min(CHUNK, hi - a)
        try:
            buf += rd.block_bin(a, n)
        except Exception:
            break
        a += n
    return bytes(buf)


def entropy_like(vals):
    """重复率：最常见值的占比。低熵 → 高重复。"""
    if not vals:
        return 0.0
    from collections import Counter
    c = Counter(vals)
    return c.most_common(1)[0][1] / float(len(vals))


def windows(buf, base, elem, nwant, tol=0.25, step=None):
    """在 buf 里找 nwant 个元素的窗口，元素全部落在合法值域且重复率合理。"""
    es = {"i8": 1, "u8": 1, "i16": 2, "u16": 2, "i32": 4}[elem]
    lo_n = int(nwant * (1 - tol))
    hi_n = int(nwant * (1 + tol))

    if elem == "i8":
        arr = buf
        ok = lambda v: 0 <= v <= 96          # 按钮/枚举用的小整数
    elif elem == "u8":
        arr = buf
        ok = lambda v: 0 <= v <= 255
    elif elem in ("i16", "u16"):
        arr = memoryview(buf).cast("h" if elem == "i16" else "H")
        ok = (lambda v: -4096 <= v <= 4096) if elem == "i16" else (lambda v: v <= 0x2000)
    else:
        if len(buf) % 4:
            buf = buf[:len(buf) // 4 * 4]
        arr = memoryview(buf).cast("i")
        ok = lambda v: -100000 <= v <= 100000

    n = len(arr)
    if n < lo_n:
        return []

    step = step or max(1, nwant // 8)
    hits = []
    i = 0
    while i + hi_n <= n:
        j = i
        while j < n and j - i < hi_n and ok(arr[j]):
            j += 1
        run = j - i
        if lo_n <= run <= hi_n:
            vals = list(arr[i:j])
            ent = entropy_like(vals)
            if 0.02 <= ent <= 0.85:          # 不能全是同一值，也不能是随机
                hits.append({
                    "addr": base + i * es,
                    "run": run,
                    "elem": elem,
                    "ent": round(ent, 4),
                    "head": vals[:12],
                    "uniq": len(set(vals)),
                })
            i = j + 1
        else:
            i = max(j, i + step)
    return hits


def cmd_scan(a):
    rd = NR.Reader()
    sl = segs(rd, a.mb)
    print("[scan] pid=%s 段 %d 个 / %.1f MB（elem=%s，目标 %d 帧 ±%.0f%%）"
          % (rd.pid(), len(sl), sum(x[2] for x in sl), a.elem, a.frames, a.tol * 100))

    total = 0
    allhits = []
    for lo, hi, mb in sl:
        buf = read_seg(rd, lo, hi)
        if not buf:
            continue
        hs = windows(buf, lo, a.elem, a.frames, a.tol)
        total += 1
        if hs:
            allhits += hs
            print("  段 0x%x (%.1f MB): %d 个候选" % (lo, mb, len(hs)))
        if len(allhits) >= a.top * 4:
            break

    allhits.sort(key=lambda h: -h["uniq"])
    print("\n[scan] 候选 %d 个（按唯一值数降序，top %d）:" % (len(allhits), a.top))
    for h in allhits[:a.top]:
        print("  0x%-14x 长度 %-5d 唯一 %-4d 熵 %.3f  %s"
              % (h["addr"], h["run"], h["uniq"], h["ent"],
                 " ".join("%d" % v for v in h["head"])))
    if not allhits:
        print("  无候选。放宽 --tol 或换 --elem 再试。")


def cmd_dump(a):
    rd = NR.Reader()
    addr = int(a.dump, 16)
    es = {"i8": 1, "u8": 1, "i16": 2, "u16": 2, "i32": 4}[a.elem]
    n = a.frames
    raw = rd.block_bin(addr, n * es)
    if len(raw) < n * es:
        print("[dump] 只读到 %d B（要 %d）" % (len(raw), n * es))
        return
    if es == 1:
        vals = list(raw)
    else:
        fmt = {2: "h", 4: "i"}[es]
        vals = list(struct.unpack("<%d%s" % (n, fmt), raw))
    print("[dump] 0x%x  %d 个 %s" % (addr, n, a.elem))
    print("  head 40:", vals[:40])
    print("  tail 40:", vals[-40:])
    from collections import Counter
    c = Counter(vals)
    print("  唯一 %d 种，top10: %s" % (len(c), c.most_common(10)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scan", action="store_true")
    ap.add_argument("--dump", default="")
    ap.add_argument("--frames", type=int, default=1630)
    ap.add_argument("--elem", default="i8", choices=["i8", "u8", "i16", "u16", "i32"])
    ap.add_argument("--tol", type=float, default=0.25)
    ap.add_argument("--mb", type=float, default=MIN_MB)
    ap.add_argument("--top", type=int, default=20)
    a = ap.parse_args()

    if a.dump:
        cmd_dump(a)
    else:
        cmd_scan(a)


if __name__ == "__main__":
    main()
