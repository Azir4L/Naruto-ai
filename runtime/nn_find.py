#!/usr/bin/env python
"""nn_find.py —— 用「忍者 ID」当路标，找游戏 AI 的输入张量缓冲区。

思路
----
游戏的 PPO 模型有 13 个输入，其中三个是「双方忍者 / 秘卷 / 通灵」的 ID 数组：
    char_ids  INT32[1,2]    ← 我方忍者 ID、对手忍者 ID
    item_ids  INT32[1,2]    ← 双方秘卷
    psy_ids   INT32[1,2]    ← 双方通灵
ID 是很大的、很独特的整数（侠隐佐助 = 90464、忍战带土 = 90114、暴怒带土 = 90110），
比「找一个会动的 float 三元组」好认一万倍。找到 char_ids 之后：

  * char_ids 附近很可能就是整个输入 arena，里面有 state_normalized[1008]；
  * state_normalized 是 6 块 × 168 维（前 3 块我方、后 3 块对手），
    里面必然有归一化的位置 / 血量，正好同时解决「内存读坐标」和「扒 1008 维语义」。

用法
----
    py nn_find.py --id 90464                 # 扫全段，找 ID 命中点
    py nn_find.py --id 90464 --ctx 20000     # 连上下文一起 dump
    py nn_find.py --spot 0x7da6...           # 看某个地址附近像不像输入 arena
"""
import os
import sys
import struct
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

CHUNK_MB = 8
NINJA_IDS = (90464, 90114, 90110, 90000, 91000)


def rw_segs(pid, max_mb=1400, min_mb=1):
    """匿名可写大段（跳过 so/jit/图形缓冲等，这些不可能放张量）。"""
    import relaunch as R
    txt = (R.su("cat /proc/%d/maps" % pid).stdout or "")
    out, total = [], 0
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 2 or "rw" not in parts[1][:2]:
            continue
        lo, hi = [int(x, 16) for x in parts[0].split("-")]
        name = parts[-1] if len(parts) >= 6 else ""
        if any(k in name for k in ("/dev/", "dalvik", "gralloc", "EGL", "jit",
                                   "media", "vdso", "vvar", "ashmem", "memfd",
                                   "houdini", ".so", ".oat", ".vdex", ".art")):
            continue
        if (hi - lo) < min_mb * 1024 * 1024:
            continue
        out.append((lo, hi))
        total += hi - lo
        if total > max_mb * 1024 * 1024:
            break
    return out


def scan_int(rd, pid, val, segs, throttle_ms=4):
    """扫 int32 == val 的位置。返回 [(addr, 附近 8 个 int32)]。"""
    hits = []
    pat = np.int32(val)
    for lo, hi in segs:
        a = lo
        while a < hi:
            n = min(CHUNK_MB * 1024 * 1024, hi - a)
            try:
                buf, _ = rd.read_block(a, n)
            except Exception:
                a += n
                continue
            arr = np.frombuffer(buf, dtype=np.int32)
            idx = np.nonzero(arr == pat)[0]
            for i in idx:
                addr = a + int(i) * 4
                try:
                    nb, _ = rd.read_block(max(0, addr - 16), 48)
                    ctx = struct.unpack("<12i", nb[:48])
                except Exception:
                    ctx = ()
                hits.append((addr, ctx))
            a += n
            if throttle_ms:
                import time
                time.sleep(throttle_ms / 1000.0)
    return hits


def looks_like_arena(rd, base, span=0x4000):
    """在 base 附近找「1008 个有限 float」的连续块 —— 那可能是 state_normalized。"""
    try:
        buf, _ = rd.read_block(base, span)
    except Exception:
        return []
    arr = np.frombuffer(buf, dtype=np.float32)
    cand = []
    LIM = len(arr) - 1008
    for off in range(0, max(0, LIM), 4):
        blk = arr[off:off + 1008]
        if not np.all(np.isfinite(blk)):
            continue
        a = np.abs(blk)
        # 归一化向量：绝大多数在 [0,1]，少量可到几十
        if (a > 1000).any():
            continue
        nz = int((a > 1e-6).sum())
        if nz < 30:
            continue
        in01 = float(((a >= 0) & (a <= 1.0)).mean())
        if in01 < 0.85:
            continue
        cand.append((base + off * 4, in01, nz))
    return cand


def spot(rd, addr, span=0x3000):
    """打印 addr 附近的内存，int / float 双视图，用来人工判断。"""
    buf, _ = rd.read_block(addr, span)
    ints = np.frombuffer(buf, dtype=np.int32)
    flts = np.frombuffer(buf, dtype=np.float32)
    print("=== 0x%x 起 %d 字节 ===" % (addr, span))
    for row in range(0, min(len(ints), 96), 8):
        chunk_i = ints[row:row + 8]
        chunk_f = flts[row:row + 8]
        print("+%04x  i=%-46s  f=%s"
              % (row * 4,
                 " ".join("%d" % v for v in chunk_i),
                 " ".join("%.3g" % v for v in chunk_f)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--id", type=int, default=0, help="要搜的忍者 ID，如 90464")
    ap.add_argument("--pid", type=int, default=0)
    ap.add_argument("--mb", type=int, default=1400)
    ap.add_argument("--ctx", type=int, default=0, help="命中后 dump 多少字节上下文")
    ap.add_argument("--spot", type=lambda x: int(x, 0), default=0)
    a = ap.parse_args()

    import nrt_state as S
    pid = a.pid or S._pid_int()
    if not pid:
        print("!! 游戏不在前台")
        return
    rd = S.reader()
    if not rd:
        print("!! nrtread 不可用")
        return
    rd.set_pid(pid)
    print("[nn] pid=%d" % pid)

    if a.spot:
        spot(rd, a.spot)
        for addr, ratio, nz in looks_like_arena(rd, a.spot, 0x4000):
            print("  ~ state_normalized 候选 0x%x  in01=%.2f nz=%d" % (addr, ratio, nz))
        return

    val = a.id or NINJA_IDS[0]
    segs = rw_segs(pid, a.mb)
    total = sum(hi - lo for lo, hi in segs)
    print("[nn] 扫 %d 段 / %.0f MB，找 int32 == %d" % (len(segs), total / 1048576.0, val))
    hits = scan_int(rd, pid, val, segs)
    print("[nn] 命中 %d 个" % len(hits))

    # 命中点的下一格也像忍者 ID（另一侧）→ 极可能是 char_ids
    good = []
    for addr, ctx in hits:
        if len(ctx) >= 5:
            nxt = ctx[1] if ctx[0] == val else None
            if nxt is not None and 85000 <= nxt <= 99000:
                good.append((addr, ctx))
    print("[nn] 其中「相邻两个都是忍者 ID」的 %d 个：" % len(good))
    for addr, ctx in good[:20]:
        print("  0x%x  ctx=%s" % (addr, ctx))

    for addr, ctx in (good or hits)[:12]:
        cand = looks_like_arena(rd, addr, 0x6000)
        if cand:
            print("  0x%x 附近 state_normalized 候选：" % addr)
            for caddr, r, nz in cand[:6]:
                print("     0x%x  in01=%.2f nz=%d" % (caddr, r, nz))
        if a.ctx:
            spot(rd, addr - 0x100, min(a.ctx, 0x3000))


if __name__ == "__main__":
    main()
