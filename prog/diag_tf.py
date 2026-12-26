# -*- coding: utf-8 -*-
"""诊断 transform.json 里的 sig9 地址到底指向什么。

读 tf-0x40 .. tf+0x120 的 16 槽，打印 klass / kname / 每个 u64 值，
并尝试把每个 u64 当作对象指针，看 kname 是否以 KH 开头。
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
MODELS = os.path.join(HERE, "..", "models")
sys.path.insert(0, RT)
sys.path.insert(0, HERE)

import addr_live as A   # noqa: E402

TF_SIG_OFF = 0x20


def main():
    d = json.load(open(os.path.join(MODELS, "transform.json"), "r", encoding="utf-8"))
    pid = int(d["pid"])
    print("[pid] %d" % pid)
    for side, key in (("self", "self_t"), ("opp", "opp_t")):
        v = d.get(key)
        if not v:
            continue
        hit = int(v, 16) if isinstance(v, str) else int(v)
        tf = hit - TF_SIG_OFF
        print("\n=== %s hit=%#x tf(=hit-0x20)=%#x ===" % (side, hit, tf))
        print("  kname(tf)      = %r" % (A.kname(pid, tf),))
        print("  kname(tf-0x20) = %r" % (A.kname(pid, tf - 0x20),))
        print("  kname(hit)     = %r" % (A.kname(pid, hit),))
        base = tf - 0x40
        b = A.rd(pid, base, 0x1a0)
        print("  rd len=%d" % len(b))
        for k in range(0, min(len(b), 0x1a0), 8):
            a = base + k
            val = int.from_bytes(b[k:k + 8], "little", signed=False)
            mark = ""
            if a == tf:
                mark += " <=tf"
            if a == hit:
                mark += " <=hit"
            if a == tf + 0x80:
                mark += " <=pos"
            if a == tf + 0x1a8:
                mark += " <=dir"
            # 作为指针试判
            nm = ""
            if 0x1000 < val < 0x800000000000:
                try:
                    s = A.kname(pid, val)
                    if s:
                        nm = "  -> %s" % s
                except Exception:
                    pass
            print("   %#014x: %#018x %22.6f%s%s"
                  % (a, val, (val / float(1 << 32)) if val < (1 << 63) else 0.0, mark, nm))


if __name__ == "__main__":
    main()
