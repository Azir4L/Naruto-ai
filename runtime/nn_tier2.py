#!/usr/bin/env python
"""判档 v2：把内存里的「张量名集合」与五档 tflite 的 name_sets.json 做集合比对。

为什么需要 v2
-------------
`nn_tier.py` 用手挑的少量短串计数，实测在实战里失效：
  - `ExpandDims1`（影独占）在内存里 0 命中；
  - `Select_1`（暗部独占）只命中 2 次且不伴随其他暗部串。
短串既可能被别处命中（`y`、`stack`），也可能因为 flatbuffer 被局部改写而不存在，
所以「数几个串」这个判据本身不牢。

v2 的做法：把模型所在段里所有含 `actionfight_ppo` 的 ASCII 串提取成**集合**，
再与五档的完整名字集合求交集，看哪一档的**名字召回率**最高。
名字数量级是 77/77/163/191/180，样本充分，不会被个别串的缺失带偏。

用法
----
    py nn_tier2.py                 # 判定当前加载的是哪一档
    py nn_tier2.py --dump          # 打印命中的名字样本
    py nn_tier2.py --mb 3000       # 限制扫描总量（默认 2600）
"""
import os
import re
import sys
import json
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

NN = os.path.join(ROOT, "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}

NEEDLE = b"actionfight_ppo"
COMMON = [b"state_normalized", b"scene_normalized", b"actionfight_ppo"]
MAXB = 256 * 1024


def segs(min_mb=4.0):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2:
            continue
        m, perm = p[0], p[1]
        path = p[5].strip() if len(p) >= 6 else ""
        if "r" not in perm:
            continue
        lo, hi = [int(x, 16) for x in m.split("-")]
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


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mb", type=int, default=2600)
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--include-excluded", action="store_true",
                    help="也扫被默认排除的段（ashmem/memfd/kgsl/gralloc/.so 等），验证线索 A")
    a = ap.parse_args()

    sets_f = os.path.join(NN, "name_sets.json")
    if not os.path.exists(sets_f):
        print("!! 先跑 tools/tier_names.py 生成 name_sets.json")
        return 2
    tier_sets = {k: set(v) for k, v in json.load(open(sets_f, encoding="utf-8")).items()}

    import nrtread
    rd = nrtread.open_reader()
    pid, ss = segs(4.0)
    print("[tier2] pid=%d 匿名大段 %d 个" % (pid, len(ss)))

    common_hits = {k: 0 for k in COMMON}
    names = set()
    total = 0
    lim = a.mb * 1048576
    for lo, hi, nm in ss:
        if total > lim:
            break
        addr = lo
        tail = b""
        while addr < hi:
            nb = min(MAXB, hi - addr)
            try:
                buf = rd.block_bin(addr, nb)
            except Exception:
                addr += nb
                tail = b""
                continue
            total += nb
            blob = tail + buf
            for k in COMMON:
                common_hits[k] += buf.count(k)
            if NEEDLE in blob:
                for m in re.finditer(rb"[ -~]{8,}", blob):
                    s = m.group().decode("ascii", "ignore")
                    if "actionfight_ppo" in s:
                        names.add(s)
            tail = blob[-4096:]
            addr += nb

    print("[tier2] 扫 %.1f MB  %.0f s" % (total / 1048576.0, 0))
    print("\n=== 通用串（确认模型已加载）===")
    for k in COMMON:
        print("  %-20s %d" % (k.decode(), common_hits[k]))
    model_on = common_hits[COMMON[0]] > 0
    print("  → 模型%s加载" % ("已" if model_on else "未"))
    print("\n=== 内存里提取到的张量名 %d 个 ===" % len(names))

    row = []
    for t in TIERS:
        inter = names & tier_sets[t]
        rec = len(inter) / max(1, len(tier_sets[t]))
        prec = len(inter) / max(1, len(names))
        row.append((t, len(inter), rec, prec))
    row.sort(key=lambda r: -r[1])
    print("  档位     命中/总数    召回率   占内存名字比")
    for t, n, rec, prec in row:
        print("  %-4s   %4d/%-4d  %6.1f%%   %5.1f%%" % (
            CN[t], n, len(tier_sets[t]), rec * 100, prec * 100))

    best = row[0]
    second = row[1] if len(row) > 1 else None
    if not model_on or best[1] == 0:
        print("\n[判读] 没拿到模型名字 → 当前不在加载模型的场景（训练场就是这样）")
        return 1
    if second and best[1] <= second[1] * 1.15:
        print("\n[判读] 前两名差距 <15%%（%s %d vs %s %d）→ 判据不够硬，需要更强的 oracle"
              % (CN[best[0]], best[1], CN[second[0]], second[1]))
        return 3
    print("\n[判读] ★ 加载的是【%s】(%s)：名字命中 %d/%d（第二 %s 只有 %d）"
          % (CN[best[0]], best[0], best[1], len(tier_sets[best[0]]),
             CN[second[0]], second[1]))

    if a.dump:
        inter = sorted(names & tier_sets[best[0]])
        print("\n=== 命中样本（前 25）===")
        for s in inter[:25]:
            print("  ", s)
        extra = sorted(names - tier_sets[best[0]])
        print("\n=== 内存有但该档没有的 %d 个（前 15）===" % len(extra))
        for s in extra[:15]:
            print("  ", s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
