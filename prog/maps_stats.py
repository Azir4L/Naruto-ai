# -*- coding: utf-8 -*-
"""统计 /proc/<pid>/maps 里段的 name 标签分布，看扫描范围是否漏掉了热数据段。

用法（runtime/ 下）:
    py -u ../prog/maps_stats.py <pid>
"""
import os
import re
import sys
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "runtime"))
import klass_rebase as KR  # noqa: E402


def main():
    pid = int(sys.argv[1])
    rows = KR.maps_rows(pid)
    print("[rows] %d" % len(rows))
    cat = Counter()
    mb = Counter()
    for lo, hi, perm, name in rows:
        n = name.strip()
        if not n:
            k = "(empty)"
        elif n.startswith("[anon"):
            k = n.split(":")[0] + ":" + (n.split(":")[1].split("]")[0] if ":" in n else "")
        elif n.startswith("["):
            k = n
        else:
            k = "FILE:" + os.path.basename(n)
        cat[k] += 1
        mb[k] += (hi - lo) / 1048576.0
    print("%-42s %6s %10s" % ("name", "count", "MB"))
    for k, c in cat.most_common(40):
        print("%-42s %6d %10.1f" % (k[:42], c, mb[k]))

    # 只看 rw 段
    print("\n--- 只 rw ---")
    cat2 = Counter()
    mb2 = Counter()
    for lo, hi, perm, name in rows:
        if not perm.startswith("rw"):
            continue
        n = name.strip()
        if not n:
            k = "(empty)"
        elif n.startswith("[anon"):
            k = n.split(":")[0] + ":" + (n.split(":")[1].split("]")[0] if ":" in n else "")
        elif n.startswith("["):
            k = n
        else:
            k = "FILE:" + os.path.basename(n)
        cat2[k] += 1
        mb2[k] += (hi - lo) / 1048576.0
    for k, c in cat2.most_common(40):
        print("%-42s %6d %10.1f" % (k[:42], c, mb2[k]))

    # 当前 qs_scan 的过滤口径：rw + name 为空 + >=1MB
    sel = [(lo, hi) for lo, hi, perm, name in rows
           if perm.startswith("rw") and not name.strip() and (hi - lo) >= (1 << 20)]
    print("\n[qs_scan 口径] %d 段 / %.0f MB" % (len(sel), sum(h - l for l, h in sel) / 1048576.0))
    # 放宽：rw + >=1MB（不管 name）
    sel2 = [(lo, hi, name) for lo, hi, perm, name in rows
            if perm.startswith("rw") and (hi - lo) >= (1 << 20)]
    print("[rw>=1MB 全量] %d 段 / %.0f MB" % (len(sel2), sum(h - l for l, h, _ in sel2) / 1048576.0))


if __name__ == "__main__":
    main()
