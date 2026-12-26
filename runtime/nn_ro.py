"""在 **只读映射** 里找 tflite（此前所有扫描器只扫 r+w 段，可能系统性漏掉）。

依据：tflite 的 `Interpreter` 走 `mmap` 时是 `r--p` / `r--s` 私有或共享只读映射；
`_seg_list()` 只保留同时含 r 与 w 的段，所以模型若以只读方式映射就永远扫不到。
本脚本对 r--p / r--s / rw-p 全部扫描，并打印命中段的路径名（含 `(deleted)`）。

用法：
    py nn_ro.py --find --min-mb 4          # 找 state_normalized / TFL3
    py nn_ro.py --bytes --min-mb 1         # 顺手试二进制指纹（五档各 3 段 128B）
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

MAXB = 256 * 1024
NEEDLES = [b"state_normalized", b"scene_normalized", b"actionfight_ppo", b"TFL3"]


def segs(min_mb=4.0, want_w=True):
    import relaunch as R
    pid = int(R.pid())
    txt = R.su("cat /proc/%d/maps" % pid).stdout
    out = []
    for line in txt.splitlines():
        p = line.split(None, 5)
        if len(p) < 2:
            continue
        perms = p[1]
        if "r" not in perms:
            continue
        if want_w and "w" not in perms:
            continue
        path = p[5].strip() if len(p) >= 6 else ""
        lo_s, hi_s = p[0].split("-")
        lo, hi = int(lo_s, 16), int(hi_s, 16)
        if hi - lo < min_mb * 1048576:
            continue
        out.append((lo, hi, perms, path or "anon"))
    out.sort(key=lambda t: -(t[1] - t[0]))
    return pid, out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--find", action="store_true")
    ap.add_argument("--bytes", action="store_true")
    ap.add_argument("--min-mb", type=float, default=4.0)
    ap.add_argument("--limit-mb", type=int, default=6000)
    ap.add_argument("--ro-only", action="store_true", help="只看不含 w 的段")
    a = ap.parse_args()

    import nrtread
    rd = nrtread.open_reader()
    pid, ss = segs(a.min_mb, want_w=not a.ro_only)
    print("[ro] pid=%d 候选段 %d 个（perms 全量）" % (pid, len(ss)))

    fp = {}
    if a.bytes:
        p = os.path.join(HERE, "..", "models", "nn", "tier_bytes.json")
        if os.path.exists(p):
            raw = json.load(open(p, encoding="utf-8"))
            for tier, lst in raw.items():
                for h in lst:
                    fp[bytes.fromhex(h)] = tier

    hits = {n: 0 for n in NEEDLES}
    where = {n: [] for n in NEEDLES}
    tcount = {}
    total = 0
    for lo, hi, perms, path in ss:
        if total > a.limit_mb * 1048576:
            break
        a_cur = lo
        seg_hit = False
        while a_cur < hi:
            nb = min(MAXB, hi - a_cur)
            try:
                buf = rd.block_bin(a_cur, nb)
            except Exception:
                a_cur += nb
                continue
            total += nb
            if buf:
                for n in NEEDLES:
                    c = buf.count(n)
                    if c:
                        hits[n] += c
                        seg_hit = True
                        if len(where[n]) < 6:
                            where[n].append("0x%x" % a_cur)
                for s, tier in fp.items():
                    if buf.count(s):
                        tcount[tier] = tcount.get(tier, 0) + 1
                        seg_hit = True
            a_cur += nb
        if seg_hit:
            print("  ★ 命中段 %08x-%08x %s %-40s"
                  % (lo, hi, perms, path[:40]))
    print("\n[ro] 共扫 %.1f MB / %d 段" % (total / 1048576.0, len(ss)))
    for n in NEEDLES:
        print("  %-22s %5d  %s" % (n.decode(), hits[n], where[n][:4]))
    if fp:
        print("  指纹:", tcount if tcount else "0")


if __name__ == "__main__":
    main()
