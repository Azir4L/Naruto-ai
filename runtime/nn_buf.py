"""nn_buf.py —— 找游戏内置 AI 模型的输入缓冲区 `state_normalized[1008]`

为什么这条路同时解决两件事
--------------------------
`state_normalized` 是 **1008 × float32 = 4032 字节的连续块**，每帧由游戏重新计算：
  · 里面必然含双方位置（归一化）、血量、CD、能量……
  · 官方模型 `pata_ai_ying_model.tflite` 直接吃它
所以找到它 = 一次性拿到「位置 + 1008 维语义」的入口，且这是 **P1 目标本身**。

判据（按强度排序）
------------------
1. **每帧都变**：间隔 120 ms 采两次，1008 个 float 里变化的比例要很高
   （只含位置的块变化 <20 个；完整 state 每帧刷新几十上百个）
2. **值域 [-10, 10]**、无 NaN/Inf —— 归一化后的特征
3. **连续 4032 字节**（1008 个 float，4 字节对齐）
4. **6 段 × 168 维结构**：段间应有相似性（前 3 段我方、后 3 段对手）

用法
    py nn_buf.py                 # 扫默认大段，打印 top 候选
    py nn_buf.py --mb 400        # 只看前 400 MB
    py nn_buf.py --addr 0x...    # 直接 dump 某处的 1008 维
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "nn_buf.json")
DIM = 1008
BLOCK = DIM * 4
MAXB = 256 * 1024


def segs(min_mb=8, max_mb=512):
    import relaunch as R
    pid = N.pid()
    out = R.su("cat /proc/%d/maps" % pid).stdout or ""
    rows = []
    for line in out.splitlines():
        q = line.split()
        if len(q) < 2 or "rw" not in q[1]:
            continue
        name = q[5] if len(q) > 5 else ""
        if any(k in name for k in ("dalvik", "jit", "gralloc", "ashmem", "memfd",
                                   "EGL", "vdso", "vvar", "[stack]", "kgsl",
                                   "libhoudini", ".so", ".oat", ".art")):
            continue
        try:
            lo, hi = [int(v, 16) for v in q[0].split("-")]
        except Exception:
            continue
        mb = (hi - lo) / 1048576.0
        if mb < min_mb or mb > max_mb:
            continue
        rows.append((lo, hi, mb, name))
    rows.sort(key=lambda r: -r[2])
    return pid, rows


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            return None
        if not b or len(b) != ln:
            return None
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def windows(a):
    """把 float 数组切成 1008 元滑窗的统计（4 字节步长，向量化）"""
    n = a.size
    if n < DIM + 4:
        return None
    x = np.clip(a, -1e9, 1e9)
    ok = np.isfinite(x)
    # 前缀和技巧：窗口内非有限值个数 / 值域
    bad = np.convolve((~ok).astype(np.int32), np.ones(DIM, np.int32), "valid")
    with np.errstate(invalid="ignore"):
        xf = np.where(ok, x, 0.0)
    s = np.convolve(xf, np.ones(DIM), "valid")
    s2 = np.convolve(xf * xf, np.ones(DIM), "valid")
    mean = s / DIM
    var = np.maximum(s2 / DIM - mean * mean, 0.0)
    return bad, mean, np.sqrt(var)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mb", type=float, default=1200)
    ap.add_argument("--gap", type=float, default=0.12)
    ap.add_argument("--top", type=int, default=25)
    ap.add_argument("--addr", default="")
    ap.add_argument("--lo", default="")
    ap.add_argument("--hi", default="")
    a = ap.parse_args()

    rd = nrtread.open_reader()
    pid, rows = segs()
    print("[nn] pid=%s  候选段 %d 个" % (pid, len(rows)))
    tot = 0.0
    picked = []
    if a.lo and a.hi:
        lo, hi = int(a.lo, 16), int(a.hi, 16)
        picked = [(lo, hi, (hi - lo) / 1048576.0)]
        tot = (hi - lo) / 1048576.0
    for lo, hi, mb, name in rows:
        if picked:
            break
        if tot + mb > a.mb:
            continue
        picked.append((lo, hi, mb))
        tot += mb
    print("[nn] 实际扫 %d 段 / %.0f MB" % (len(picked), tot))

    if a.addr:
        ad = int(a.addr, 16)
        b = rd.block_bin(ad, BLOCK)
        v = np.frombuffer(b, dtype="<f4")
        print("[nn] %#x 前 32 维：%s" % (ad, np.round(v[:32], 4).tolist()))
        print("[nn] 6×168 各段均值：",
              [round(float(v[i * 168:(i + 1) * 168].mean()), 4) for i in range(6)])
        return 0

    hits = []
    for si, (lo, hi, mb) in enumerate(picked):
        A = readseg(rd, lo, hi)
        time.sleep(a.gap)
        B = readseg(rd, lo, hi)
        if A is None or B is None:
            print("  [%d/%d] %#x 读失败" % (si + 1, len(picked), lo))
            continue
        n = min(A.size, B.size)
        A, B = A[:n], B[:n]
        # 变化统计：按 DIM 窗口数变化个数
        ch = (~((A == B) | (np.isnan(A) & np.isnan(B)))).astype(np.int32)
        c = np.convolve(ch, np.ones(DIM, np.int32), "valid")
        if c.size == 0:
            continue
        # 值域检查：用 B 的滑窗
        w = windows(B)
        if w is None:
            continue
        bad, mean, std = w
        if bad.size != c.size:
            m = min(bad.size, c.size)
            bad, mean, std, c = bad[:m], mean[:m], std[:m], c[:m]
        ok = ((bad == 0) & (c >= 80) & (np.abs(mean) < 10.0)
              & (std > 1e-4) & (std < 20.0))
        idx = np.nonzero(ok)[0]
        if idx.size:
            # 每 4 KB 只留变化最多的一个，避免同一块刷屏
            step = max(1, 1024 // 4 // DIM)
            keep = []
            for i in idx:
                if keep and i - keep[-1] < step:
                    if c[i] > c[keep[-1]]:
                        keep[-1] = i
                else:
                    keep.append(i)
            for i in keep:
                hits.append(dict(addr=lo + int(i) * 4, chg=int(c[i]),
                                 mean=round(float(mean[i]), 4),
                                 std=round(float(std[i]), 4), mb=round(mb, 1)))
        print("  [%d/%d] %#x-… %.0fMB  窗口命中 %d  高变 %d"
              % (si + 1, len(picked), lo, mb, idx.size,
                 int((c >= 80).sum())))

    hits.sort(key=lambda h: -h["chg"])
    print("\n  %-18s  变化维  mean    std   段MB" % "地址")
    for h in hits[:a.top]:
        print("  %#018x  %5d  %6.3f %6.3f  %5.0f"
              % (h["addr"], h["chg"], h["mean"], h["std"], h["mb"]))

    json.dump(dict(pid=int(pid), t=time.time(), hits=hits[:200]),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n[nn] 写入 %s（%d 个候选）" % (CACHE, len(hits)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
