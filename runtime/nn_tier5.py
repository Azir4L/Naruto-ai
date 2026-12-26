#!/usr/bin/env python
"""判档 v5（终结版）：在内存里找 tflite flatbuffer 本体，逐字节与五个文件比对。

原理
----
tflite 文件 = 4 字节 root-table offset + `TFL3` magic + flatbuffer。
游戏不是 mmap 而是把整份文件读进匿名堆（`maps` 里 tflite 映射 0 条），
所以内存里应当存在一份**字节级完整**的副本。
找到 `TFL3` 后往前 4 字节即为缓冲区起点，向后取 15.3 MB 与五个文件做 diff，
谁的全文件 sha256 对上就是哪一档 —— 这是没有争议的判据。

用法
----
    py nn_tier5.py                  # 找 TFL3 并逐字节比对
    py nn_tier5.py --span 2400      # 限制扫描总量（MB）
    py nn_tier5.py --relax 64       # 允许前 64 字节不同（应对运行时改写）
"""
import os
import sys
import time
import hashlib
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

NN = os.path.join(ROOT, "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}
MAGIC = b"TFL3"
MAXB = 256 * 1024


def segs(min_mb=1.0):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2:
            continue
        mp, perm = p[0], p[1]
        path = p[5].strip() if len(p) >= 6 else ""
        if "r" not in perm:
            continue
        lo, hi = [int(x, 16) for x in mp.split("-")]
        if hi - lo < min_mb * 1048576:
            continue
        bad = any(k in path for k in (
            "dalvik", "jit-cache", "jit-zygote", "gralloc", "ashmem", "memfd",
            "EGL", "vdso", "vvar", "[stack]", "kgsl", ".oat", ".art",
            "/dev/zero", "/data/app", "/system", "/apex", "/dev/fastpipe"))
        if bad:
            continue
        out.append((lo, hi, path or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def find_magic(limit_mb):
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = segs(1.0)
    print("[tier5] pid=%d 段 %d 个" % (pid, len(ss)))
    hits = []
    total = 0
    lim = limit_mb * 1048576
    for lo, hi, nm in ss:
        if total > lim:
            break
        addr = lo
        tail = b""
        tail_off = lo
        while addr < hi:
            nb = min(MAXB, hi - addr)
            try:
                buf = rd.block_bin(addr, nb)
            except Exception:
                addr += nb
                tail = b""
                tail_off = addr
                continue
            total += nb
            blob = tail + buf
            base = tail_off
            i = blob.find(MAGIC)
            while i >= 0:
                hits.append((base + i - 4, nm))     # TFL3 前 4 字节 = 缓冲起点
                i = blob.find(MAGIC, i + 1)
            keep = min(4096, len(blob))
            tail = blob[-keep:] if keep else b""
            tail_off = addr + nb - keep
            addr += nb
    print("[tier5] 扫 %.1f MB，TFL3 命中 %d 处" % (total / 1048576.0, len(hits)))
    return pid, hits


def dump(addr, size):
    import nrtread
    rd = nrtread.open_reader()
    out = bytearray()
    a = addr
    end = addr + size
    while a < end:
        nb = min(MAXB, end - a)
        try:
            b = rd.block_bin(a, nb)
        except Exception:
            return None
        if not b:
            return None
        out.extend(b)
        a += nb
    return bytes(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--span", type=int, default=2400)
    ap.add_argument("--relax", type=int, default=0,
                    help="允许头部若干字节不同（默认 0 = 严格 sha256）")
    a = ap.parse_args()

    files = {}
    for t in TIERS:
        f = os.path.join(NN, "pata_ai_%s_model.tflite" % t)
        b = open(f, "rb").read()
        files[t] = (b, hashlib.sha256(b).hexdigest())
    size = len(files["anbu"][0])
    print("[tier5] 基准大小 %d（anbu）；各档大小 %s" %
          (size, {CN[t]: len(files[t][0]) for t in TIERS}))

    pid, hits = find_magic(a.span)
    if not hits:
        print("\n[判读] 没找到 TFL3 → 模型未加载（训练场就是这样）")
        return 1

    verdict = []
    for addr, nm in hits[:6]:
        blob = dump(addr, max(size, len(files["ying"][0])))
        if blob is None:
            print("  0x%x 读失败" % addr)
            continue
        h = hashlib.sha256(blob[:size]).hexdigest()
        same = [t for t in TIERS if len(files[t][0]) == size and files[t][1] == h]
        # 逐档算「前 N 字节完全一致的最长前缀」
        best_len, best_t = -1, None
        for t in TIERS:
            fb = files[t][0]
            n = 0
            m = min(len(fb), len(blob))
            while n < m and fb[n] == blob[n]:
                n += 1
            if n > best_len:
                best_len, best_t = n, t
        verdict.append((addr, nm, same, best_t, best_len))
        print("  0x%x [%s] sha256=%s  完全一致=%s  最长公共前缀=%d(%s)"
              % (addr, nm, h[:16], [CN[x] for x in same] or "无",
                 best_len, CN[best_t]))

    print()
    exact = [v for v in verdict if v[2]]
    if exact:
        t = exact[0][2][0]
        print("[判读] ★★★ 逐字节相同 → 内存里加载的就是【%s】文件本体" % CN[t])
        return 0
    good = [v for v in verdict if v[4] >= size - a.relax]
    if good:
        print("[判读] ★★ 最长公共前缀 %d/%d → 最可能是【%s】（不是逐字节相同，可能被局部改写）"
              % (good[0][4], size, CN[good[0][3]]))
        return 0
    print("[判读] 都不匹配：最长一致前缀只有 %d/%d → 内存里不是这五个文件的原样副本"
          % (max(v[4] for v in verdict), size))
    return 3


if __name__ == "__main__":
    sys.exit(main())
