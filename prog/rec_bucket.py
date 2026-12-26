# -*- coding: utf-8 -*-
"""rec_bucket.py —— 把录像 varint 流切成「每玩家每帧」的事件桶，判据：
   遇到 (1,p,1,499,slot,frame,1,64) 就切帧；其间 (1,p,1,type,...) 的事件归入当前帧。
目的：验证「录像 = 逐帧动作/状态事件流」，并给出每帧事件数与 type 分布。
用法：py -u prog/rec_bucket.py ..\.cap\rec\watch1.pvp
"""
import sys, os, struct
from collections import Counter, defaultdict
from rec_final import rv, parse, peel, varints


def cores_of(v):
    """返回 [(i, p, slot, frame)] —— 严格 8 元核心。"""
    out = []
    for i in range(len(v) - 7):
        if v[i] == 1 and v[i + 1] in (1, 2) and v[i + 2] == 1 and v[i + 3] == 499 \
                and v[i + 6] == 1 and v[i + 7] == 64:
            out.append((i, v[i + 1], v[i + 4], v[i + 5]))
    return out


def heads_of(v):
    """所有 (1,p,1,type) 头的位置。"""
    return [(i, v[i + 1], v[i + 3]) for i in range(len(v) - 3)
            if v[i] == 1 and v[i + 1] in (1, 2) and v[i + 2] == 1]


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "../.cap/rec/watch1.pvp"
    data = open(path, "rb").read()
    f3 = [v for (f, w, v) in parse(data) if f == 3 and w == 2][0]
    segs = [v for (f, w, v) in parse(f3) if f == 1 and w == 2]
    print("[file] %s %d B  segs=%d" % (os.path.basename(path), len(data), len(segs)))

    grand = Counter()
    frames_per_seg = []
    for si, seg in enumerate(segs):
        body = peel(seg)
        v = varints(body)
        cores = cores_of(v)
        heads = heads_of(v)
        core_at = {c[0]: c for c in cores}

        # 按 core 位置切桶：桶 k 覆盖 [cores[k], cores[k+1])，事件头落在这个区间就属于它
        buckets = []
        for k, c in enumerate(cores):
            lo = c[0]
            hi = cores[k + 1][0] if k + 1 < len(cores) else len(v)
            evs = []
            for (hi_, p, t) in heads:
                if lo < hi_ < hi and t != 499:
                    # args 长度 = 到下一个头的距离
                    nxt = [h for (h, _, _) in heads if h > hi_]
                    end = nxt[0] if nxt else hi
                    args = v[hi_ + 4:end]
                    while args and args[-1] == 0:
                        args = args[:-1]
                    evs.append((t, tuple(args)))
            buckets.append((c[1], c[2], c[3], evs))

        nfr = len(buckets)
        frames_per_seg.append((si, nfr, len(cores), len(heads), len(v)))
        nev = Counter(len(b[3]) for b in buckets)
        types = Counter(t for b in buckets for (t, a) in b[3])
        print("\n[seg%d] varints=%d cores=%d heads=%d  帧桶=%d" % (si, len(v), len(cores), len(heads), nfr))
        print("  每帧事件数分布: %s" % sorted(nev.items())[:12])
        print("  事件 type 分布: %s" % types.most_common(12))
        print("  帧号范围: p1 %s  p2 %s" % (
            (min([b[2] for b in buckets if b[0] == 1] or [0]), max([b[2] for b in buckets if b[0] == 1] or [0])),
            (min([b[2] for b in buckets if b[0] == 2] or [0]), max([b[2] for b in buckets if b[0] == 2] or [0]))))
        # 打印前 12 个桶
        for b in buckets[:12]:
            print("    p%d slot=%d frame=%-3d evs=%s" % (b[0], b[1], b[2], b[3][:4]))
        for t, a in types.items():
            grand[t] += a

    print("\n=== 汇总 ===")
    print("每段 (seg, 帧桶, cores, heads, varints):", frames_per_seg)
    print("全局事件 type:", grand.most_common(20))


if __name__ == "__main__":
    main()
