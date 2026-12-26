#!/usr/bin/env python
"""判档 v4（最强判据）：把内存里的名字序列与五档 tflite 的**文件名序列**按顺序比对。

为什么需要 v4
-------------
v3 用「独占名集合」，实测内存里只捞到 37 个名字、独占名命中 5 个（暗部）——
方向对，但样本太薄，任何单个串的巧合都可能翻转结论。

flatbuffer 的 string table 是**按文件顺序连续存放**的，所以内存里读到的名字**顺序**
与该档文件的字符串顺序高度一致。用 `difflib.SequenceMatcher` 比序列相似度，
正确档应该远高于其他档 —— 这比集合计数硬得多，也不受「只捞到一部分名字」影响。

用法
----
    py nn_tier4.py              # 扫 + 判决，落盘 models/nn/tier4_<ts>.json
    py nn_tier4.py --mb 3000
    py nn_tier4.py --seq-only   # 只打印内存名字序列，不做判决（离线分析用）
"""
import os
import re
import sys
import json
import time
import difflib
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

NN = os.path.join(ROOT, "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}

NEEDLE = b"actionfight_ppo"
STATE = b"state_normalized"
MAXB = 256 * 1024
PREFIX = "actionfight_ppo"


def file_sequence(tier):
    """按文件字节顺序取该档的名字序列（保留重复，便于顺序比对）。"""
    f = os.path.join(NN, "pata_ai_%s_model.tflite" % tier)
    b = open(f, "rb").read()
    seq = []
    for m in re.finditer(rb"[ -~]{8,}", b):
        s = m.group().decode("ascii", "ignore")
        if PREFIX in s or s in ("state_normalized", "scene_normalized"):
            # 一条 string 里可能粘了多个名字（flatbuffer 连续存放）
            parts = split_names(s)
            seq.extend(parts)
    return seq


def split_names(s):
    """把 'a/actionfight_ppo/...b/actionfight_ppo/...' 这种粘连串拆成单名。"""
    out = []
    idx = [m.start() for m in re.finditer(re.escape(PREFIX), s)]
    if not idx:
        return [s]
    # 名字都以前缀开头；若字符串不以 PREFIX 开头，第一段是前缀前的残片
    if idx[0] > 0:
        out.append(s[:idx[0]])
    for i, p in enumerate(idx):
        end = idx[i + 1] if i + 1 < len(idx) else len(s)
        out.append(s[p:end])
    return [x for x in out if x]


def mem_segments(min_mb=4.0):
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
            "dalvik", "jit", "gralloc", "ashmem", "memfd", "EGL", "vdso", "vvar",
            "[stack]", "kgsl", ".so", ".oat", ".art", "/dev/zero", "/data/app",
            "/system", "/apex"))
        if bad:
            continue
        out.append((lo, hi, path or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def scan(limit_mb):
    """返回 [(addr, name), ...] 按地址顺序。"""
    import nrtread
    rd = nrtread.open_reader()
    pid, ss = mem_segments(4.0)
    pairs = []
    n_state = 0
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
            n_state += buf.count(STATE)
            blob = tail + buf
            base = tail_off
            if NEEDLE in blob or STATE in blob:
                for m in re.finditer(rb"[ -~]{8,}", blob):
                    s = m.group().decode("ascii", "ignore")
                    if PREFIX not in s and s not in ("state_normalized",
                                                     "scene_normalized"):
                        continue
                    at = base + m.start()
                    for part in split_names(s):
                        pairs.append((at, part))
                        at += len(part)
            keep = min(4096, len(blob))
            tail = blob[-keep:] if keep else b""
            tail_off = addr + nb - keep
            addr += nb
    print("[tier4] pid=%d 段 %d，扫 %.1f MB，state_normalized %d 处，名字 %d 条"
          % (pid, len(ss), total / 1048576.0, n_state, len(pairs)))
    return pid, pairs, n_state


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mb", type=int, default=2700)
    ap.add_argument("--seq-only", action="store_true")
    ap.add_argument("--tag", default="")
    a = ap.parse_args()

    pid, pairs, n_state = scan(a.mb)
    if a.seq_only:
        for at, s in pairs[:80]:
            print("  0x%x  %s" % (at, s[:100]))
        return 0

    # 去重但保序（同一段内存可能被重复扫到边界）
    seen = set()
    mseq = []
    for at, s in pairs:
        k = (at, s)
        if k in seen:
            continue
        seen.add(k)
        mseq.append(s)

    print("内存名字序列（去重后 %d）:" % len(mseq))
    for s in mseq[:8]:
        print("   ", s[:96])

    scores = []
    for t in TIERS:
        fseq = file_sequence(t)
        sm = difflib.SequenceMatcher(None, mseq, fseq, autojunk=False)
        # 用「内存序列被文件序列覆盖的比例」当主指标（内存只有一部分）
        matched = sum(bl.size for bl in sm.get_matching_blocks())
        cov = matched / max(1, len(mseq))
        scores.append((t, cov, sm.ratio(), len(fseq)))
    scores.sort(key=lambda r: -r[1])
    print("\n  档位    内存序列被覆盖   整体相似度   文件名字数")
    for t, cov, ratio, nf in scores:
        print("  %-4s   %6.1f%%        %6.3f      %d" % (CN[t], cov * 100, ratio, nf))

    best, second = scores[0], scores[1]
    gap = best[1] - second[1]
    print()
    if n_state <= 0:
        print("[判读] 没有 state_normalized → 模型未加载")
        return 1
    if gap < 0.10:
        print("[判读] 前两名覆盖差 %.1f%% < 10%% → 判据仍不够硬" % (gap * 100))
        return 3
    print("[判读] ★★★ 判决：加载的是【%s】—— 内存序列被覆盖 %.1f%%，第二 %s 只有 %.1f%%（差 %.1f 个百分点）"
          % (CN[best[0]], best[1] * 100, CN[second[0]], second[1] * 100, gap * 100))

    out = os.path.join(NN, "tier4_%s%s.json" % (time.strftime("%m%d-%H%M%S"), a.tag))
    json.dump({"pid": pid, "n_state": n_state, "mseq": mseq,
               "scores": [{"tier": t, "cov": c, "ratio": r, "nf": n}
                          for t, c, r, n in scores]},
              open(out, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[save] %s" % out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
