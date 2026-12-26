#!/usr/bin/env python
"""nn_hook.py —— 顺着「内置 AI 读什么」去拿观测维度

## 为什么走这条路（用户 2026-11-05 提的）

我们自己的 obs 只有 24 维，而游戏内置 AI 吃的是 `state_normalized[1008]`。
**1008 维里必然已经包含了官方算好的血量/奥义点/CD/距离/受击框/形态……**
也就是我们花两周一个个自己测的东西，游戏自己算了一份完整的。

所以最高效的拿法不是继续自己测，而是：
  1. 找到内置 AI 的 tflite 在内存里的位置（证明它真的被加载、在跑）；
  2. 顺着 tflite 解释器的张量表找到 `state_normalized` 的张量结构体；
  3. 从结构体里读 `data` 指针 → 那就是**每帧被写入的 1008 维输入缓冲**；
  4. 对着它做「扰动实验」（走一步/掉血/放技能），逐维看变化 → 反推每一维的语义。

## 判据（从强到弱）

    A. 内存里出现 `TFL3` magic（0x33464C54）→ tflite flatbuffer 已加载
    B. 内存里出现 ASCII `state_normalized` → 模型自带的张量名，**且只有模型里有**
       （全工程 grep 过：策划/lua/配置里都没有这个字符串）
    C. `state_normalized` 地址附近 8 字节内出现指向它的指针 → 张量表
    D. TfLiteTensor 结构体：紧邻 `name` 指针的位置有 dims=[1,1008] 与 data 指针

## 用法

    py nn_hook.py --find          # 只扫 A / B 两条（约 30~60 s）
    py nn_hook.py --find --mb 2400
    py nn_hook.py --ptr 0x...     # 对某个地址找「谁指向它」
    py nn_hook.py --dump 0x...    # dump 1008 维看值域
"""
import argparse
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import relaunch as R    # noqa: E402

MAXB = 256 * 1024
TFL3 = b"TFL3"
NEEDLES = {
    b"TFL3": "tflite-magic",
    b"state_normalized": "tensor-name",
    b"scene_normalized": "tensor-name",
    b"element_normals": "tensor-name",
    b"action_mask_fight": "tensor-name",
    b"actionfight_ppo": "graph-name",
}


def segs(min_mb=4.0, max_mb=4096.0):
    """只取匿名 rw 大段（模型/堆都在这里；.so/.art/dalvik 全排除）。"""
    pid = int(R.pid())
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    rows = []
    for line in out.splitlines():
        q = line.split()
        if len(q) < 2 or "rw" not in q[1]:
            continue
        nm = q[5] if len(q) > 5 else ""
        if any(k in nm for k in ("dalvik", "jit", "gralloc", "ashmem", "memfd",
                                 "EGL", "vdso", "vvar", "[stack]", "kgsl",
                                 "libhoudini", ".so", ".oat", ".art", "/dev/zero",
                                 "/data/app", "/system", "/apex")):
            continue
        try:
            lo, hi = [int(v, 16) for v in q[0].split("-")]
        except Exception:
            continue
        mb = (hi - lo) / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        rows.append((lo, hi, mb, nm))
    rows.sort(key=lambda r: -r[2])
    return pid, rows


def scan_seg(rd, lo, hi, needles, step=MAXB):
    """在 [lo,hi) 里找 needles，返回 [(addr, kind)]。"""
    hits = []
    cur = lo
    overlap = max(len(k) for k in needles) - 1
    tail = b""
    while cur < hi:
        ln = min(step, hi - cur)
        try:
            buf = rd.block_bin(cur, ln)
        except Exception:
            cur += ln
            tail = b""
            continue
        if not buf or len(buf) != ln:
            cur += ln
            tail = b""
            continue
        blk = tail + buf
        base = cur - len(tail)
        for nd, kind in needles.items():
            start = 0
            while True:
                i = blk.find(nd, start)
                if i < 0:
                    break
                hits.append((base + i, kind))
                start = i + 1
        tail = blk[-overlap:] if overlap > 0 else b""
        cur += ln
    return hits


def cmd_find(a):
    rd = nrtread.open_reader()
    pid, rows = segs()
    tot = sum(r[2] for r in rows)
    print("[hook] pid=%s  匿名 rw 段 %d 个 / %.0f MB" % (pid, len(rows), tot))
    t0 = time.time()
    allh = []
    done = 0.0
    for i, (lo, hi, mb, nm) in enumerate(rows):
        if done + mb > a.mb:
            continue
        h = scan_seg(rd, lo, hi, NEEDLES)
        done += mb
        if h:
            allh.extend([(ad, kd, lo, hi) for ad, kd in h])
            print("  [%2d] %#x-… %6.1fMB  命中 %d  (%.0fs)"
                  % (i, lo, mb, len(h), time.time() - t0))
    print("[hook] 扫完 %.0f MB / %.1fs  命中 %d" % (done, time.time() - t0, len(allh)))
    if not allh:
        print("[hook] 一条都没命中 → 模型可能没被加载（或游戏在 mmap 上跑，已被上面过滤）")
        return 1
    kinds = {}
    for ad, kd, lo, hi in allh:
        kinds.setdefault(kd, []).append(ad)
    for kd, ads in sorted(kinds.items()):
        print("  %-12s %3d 处  首末 %#x … %#x" % (kd, len(ads), min(ads), max(ads)))
    # 张量名所在的连续块：模型 flatbuffer 起点 ≈ 同名/相邻名的区域
    names = sorted(set(ad for ad, kd, _, _ in allh if kd == "tensor-name"))
    if names:
        print("\n[hook] 张量名地址（第一个 = `%s` 类名字串）:" % "state_normalized")
        for ad in names[:20]:
            try:
                s = rd.block_bin(ad, 64).split(b"\x00")[0].decode("ascii", "replace")
            except Exception:
                s = "?"
            print("  %#018x  %s" % (ad, s))
    magics = sorted(set(ad for ad, kd, _, _ in allh if kd == "tflite-magic"))
    if magics:
        print("\n[hook] TFL3 magic %d 处，首末 %#x … %#x"
              % (len(magics), magics[0], magics[-1]))
    return 0


def cmd_ptr(a):
    """找谁指向 addr（8 字节小端）。用于从张量名反查张量表。"""
    rd = nrtread.open_reader()
    target = int(a.ptr, 16)
    pat = struct.pack("<Q", target)
    pid, rows = segs()
    print("[ptr] 找指向 %#x 的指针，扫 %d 段" % (target, len(rows)))
    found = []
    t0 = time.time()
    for i, (lo, hi, mb, nm) in enumerate(rows):
        cur = lo
        tail = b""
        while cur < hi:
            ln = min(MAXB, hi - cur)
            try:
                buf = rd.block_bin(cur, ln)
            except Exception:
                cur += ln
                tail = b""
                continue
            if not buf or len(buf) != ln:
                cur += ln
                tail = b""
                continue
            blk = tail + buf
            base = cur - len(tail)
            s = 0
            while True:
                j = blk.find(pat, s)
                if j < 0:
                    break
                found.append(base + j)
                s = j + 1
            tail = blk[-7:]
            cur += ln
        if found:
            print("  段 %#x (%5.1fMB) 累计 %d" % (lo, mb, len(found)))
    print("[ptr] 共 %d 处 / %.0fs" % (len(found), time.time() - t0))
    for ad in found[:40]:
        print("  %#018x" % ad)
    return 0


def cmd_dump(a):
    rd = nrtread.open_reader()
    ad = int(a.addr, 16)
    n = a.dim or 1008
    b = rd.block_bin(ad, n * 4)
    v = np.frombuffer(b, dtype="<f4")
    print("[dump] %#x  %d 维" % (ad, v.size))
    print("  值域 [%.4f, %.4f]  mean %.4f  std %.4f  finite %d/%d"
          % (np.nanmin(v), np.nanmax(v), np.nanmean(v), np.nanstd(v),
             int(np.isfinite(v).sum()), v.size))
    for i in range(0, min(v.size, 96), 12):
        print("  [%4d] %s" % (i, np.round(v[i:i + 12], 4).tolist()))
    if v.size >= 1008:
        print("  6×168 段均值：",
              [round(float(v[i * 168:(i + 1) * 168].mean()), 4) for i in range(6)])
    return 0


def cmd_dims(a):
    """按 TfLiteTensor 的 dims 数组找张量结构体。

    输入张量的 dims 是 int32 数组，例如 state_normalized 的 `[1, 1008]`
    （byte pattern `01000000 F0030000`）。找到 dims 只是第一步，还要顺藤摸瓜
    找结构体里的 `data.raw` 指针 —— 那才是每帧被写入的缓冲。
    """
    rd = nrtread.open_reader()
    shape = [int(x) for x in a.dims.split(",") if x.strip()]
    pat = b"".join(struct.pack("<i", v) for v in shape)
    print("[dims] 形状 %s  pattern=%s" % (shape, pat.hex()))
    pid, rows = segs(min_mb=a.min_mb)
    print("[dims] pid=%s  段 %d 个" % (pid, len(rows)))
    hits = []
    t0 = time.time()
    for lo, hi, mb, nm in rows:
        cur, tail = lo, b""
        while cur < hi:
            ln = min(MAXB, hi - cur)
            try:
                buf = rd.block_bin(cur, ln)
            except Exception:
                cur += ln
                tail = b""
                continue
            if not buf or len(buf) != ln:
                cur += ln
                tail = b""
                continue
            blk = tail + buf
            base = cur - len(tail)
            s = 0
            while True:
                j = blk.find(pat, s)
                if j < 0:
                    break
                hits.append((base + j, lo))
                s = j + 4
            tail = blk[-(len(pat) - 1):]
            cur += ln
    print("[dims] 命中 %d 处 / %.0fs" % (len(hits), time.time() - t0))
    for ad, seg in hits[:40]:
        print("  dims@%#018x  (段 %#x)" % (ad, seg))
    # 把 dims 地址落盘，供 --struct 反查 TfLiteTensor
    try:
        with open(os.path.join(HERE, "..", "models", "nn_dims.json"), "w",
                  encoding="utf-8") as f:
            import json
            json.dump({"pid": pid, "shape": shape,
                       "addrs": ["0x%x" % ad for ad, _ in hits]}, f, indent=1)
        print("[dims] 写入 models/nn_dims.json")
    except Exception as e:
        print("[dims] 落盘失败: %s" % e)

    n = 1
    for v in shape:
        n *= v
    good = []
    for ad, seg in hits:
        try:
            ctx = rd.block_bin(ad - 0x40, 0xC0)
        except Exception:
            continue
        qs = struct.unpack("<%dQ" % (len(ctx) // 8), ctx)
        # 在 ±0x40 里找看起来像堆指针的 qword
        for q in qs:
            if 0x1000000000 < q < 0x800000000000 and (q & 3) == 0:
                try:
                    b = rd.block_bin(q, min(n * 4, 4096))
                except Exception:
                    continue
                if not b or len(b) < 64:
                    continue
                v = np.frombuffer(b[:len(b) // 4 * 4], dtype="<f4")
                fin = np.isfinite(v)
                if fin.mean() < 0.98:
                    continue
                vv = v[fin]
                if vv.size < 64:
                    continue
                sd = float(vv.std())
                if not (1e-6 < sd < 200.0):
                    continue
                good.append((ad, q, float(vv.mean()), sd, vv.size))
                break
    print("[dims] 带可用 data 指针的 %d 处：" % len(good))
    for ad, q, mu, sd, cnt in good[:30]:
        print("  dims@%#018x  data=%#018x  n=%d  mean=%.4f  std=%.4f"
              % (ad, q, cnt, mu, sd))
    return 0


def cmd_main_old():
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--ptr", default="")
    ap.add_argument("--dump", default="")
    ap.add_argument("--scan-dims", action="store_true")
    ap.add_argument("--dims", default="1,1008")
    ap.add_argument("--min-mb", type=float, default=2.0)
    ap.add_argument("--dim", type=int, default=1008)
    ap.add_argument("--mb", type=float, default=2600)
    a = ap.parse_args()
    if a.ptr:
        return cmd_ptr(a)
    if a.dump:
        return cmd_dump(a)
    if a.scan_dims:
        return cmd_dims(a)
    return cmd_find(a)


if __name__ == "__main__":
    sys.exit(main())
