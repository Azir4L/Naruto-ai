"""扫「小段」（<8MB 的 355 个匿名段 / 342.7 MB）—— 之前 min_mb=8 从未碰过的区域。

判据分层，先便宜后贵：
  1) 字节级差分：0.35 s 双读，找出真在变的段（战斗中有活动的段应该是个位数）
  2) 只在活跃段里做 FighterState 解码 + hp 因果
  3) 打印「活跃段 → 解出对象数 → hp 变化」

用法：
    py fs_small.py --probe            # 只做第 1 步，列出活跃段
    py fs_small.py --hp --act 10      # 在活跃段做 hp 因果
"""
import sys, os, time, argparse, re, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import nrtread as NR
import relaunch as R
import proto_find as PF
import proto_pair3 as P3
import nrtnet as NN

MAXB = 256 * 1024


def anon_segs(rd, lo_mb=0.1, hi_mb=8.0):
    """从 /proc/<pid>/maps 取匿名可写段，按大小过滤。"""
    p = rd.pid()
    t = R.su("cat /proc/%s/maps" % p).stdout
    out = []
    for line in t.splitlines():
        m = re.match(r"([0-9a-f]+)-([0-9a-f]+)\s+(\S+)\s+\S+\s+\S+\s+\S+\s*(.*)", line)
        if not m:
            continue
        a, b, perm, name = int(m.group(1), 16), int(m.group(2), 16), m.group(3), m.group(4).strip()
        if "w" not in perm:
            continue
        if name and not name.startswith("[anon:"):
            continue          # 只要匿名段（文件映射与 dalvik 不在候选）
        if name.startswith("[anon:dalvik"):
            continue
        mb = (b - a) / 1048576.0
        if mb < lo_mb or mb >= hi_mb:
            continue
        out.append((a, b, mb))
    out.sort(key=lambda x: -x[2])
    return out


def read_seg(rd, a, b):
    parts = []
    cur = a
    while cur < b:
        n = min(MAXB, b - cur)
        try:
            parts.append(bytes(rd.block_bin(cur, n)))
        except Exception:
            parts.append(b"\x00" * n)
        cur += n
    return b"".join(parts)


def probe(rd, segs, gap=0.35):
    """字节差分，返回活跃段列表 [(a,b,mb,changed)]"""
    A = {}
    for a, b, mb in segs:
        try:
            A[a] = read_seg(rd, a, b)
        except Exception:
            pass
    time.sleep(gap)
    act = []
    for a, b, mb in segs:
        if a not in A:
            continue
        try:
            B = read_seg(rd, a, b)
        except Exception:
            continue
        x1 = np.frombuffer(A[a], dtype=np.uint8)
        x2 = np.frombuffer(B, dtype=np.uint8)
        k = min(len(x1), len(x2))
        if k == 0:
            continue
        n = int(np.count_nonzero(x1[:k] != x2[:k]))
        if len(x1) != len(x2):
            n += abs(len(x1) - len(x2))
        if n > 0:
            act.append((a, b, mb, n))
    act.sort(key=lambda x: -x[3])
    return act


def dec(rd, sch, a, b):
    try:
        buf = read_seg(rd, a, b)
    except Exception:
        return {}
    out = {}
    for s in __import__("proto_fast").msg_starts(buf, a, limit=6000):
        d, k = P3._dec_at(buf, a, s, sch)
        if not P3.good(d):
            continue
        cid = P3._scalar(d.get("char_id")) if isinstance(d.get("char_id"), list) else d.get("char_id")
        hp = d.get("hp")
        if not isinstance(cid, (int, float)) or not isinstance(hp, (int, float)):
            continue
        out[s] = (P3.base_of(int(cid)), int(hp), k)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--hp", action="store_true")
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--settle", type=float, default=1.8)
    ap.add_argument("--lo", type=float, default=0.1)
    ap.add_argument("--hi", type=float, default=8.0)
    ap.add_argument("--gap", type=float, default=0.35)
    ap.add_argument("--top", type=int, default=14, help="只对前 N 个活跃段做字段解码")
    a = ap.parse_args()

    rd = NR.Reader()
    segs = anon_segs(rd, a.lo, a.hi)
    print("[small] 段 %d 个 / %.1f MB（%.2f~%.2f MB）"
          % (len(segs), sum(s[2] for s in segs), a.lo, a.hi), flush=True)

    t0 = time.time()
    act = probe(rd, segs, a.gap)
    print("[small] 字节差分 %.1fs → 活跃段 %d 个" % (time.time() - t0, len(act)), flush=True)
    for x, y, mb, n in act[:a.top]:
        print("   %x %6.2f MB  变化 %d 字节" % (x, mb, n), flush=True)

    if not a.hp:
        rd.close()
        return 0

    sch = PF.load_schema()
    live = [(x, y) for x, y, mb, n in act[:a.top]]
    if not live:
        print("[small] 无活跃段，跳过 hp", flush=True)
        rd.close()
        return 1

    A = {}
    for x, y in live:
        A.update(dec(rd, sch, x, y))
    print("[small] 拍 A 解出对象 %d 个" % len(A), flush=True)

    cli = NN.ActClient()
    cli.send("act1 %d" % a.act)
    time.sleep(a.settle)
    cli.send("act1 8")
    time.sleep(0.15)

    B = {}
    for x, y in live:
        B.update(dec(rd, sch, x, y))
    print("[small] 拍 B 解出对象 %d 个" % len(B), flush=True)

    drop = []
    for addr, (base, hp, k) in A.items():
        nb = B.get(addr)
        if nb and nb[1] < hp - 50:
            drop.append((hp - nb[1], base, addr, hp, nb[1]))
    drop.sort(reverse=True)
    print("[small] 同地址 hp 下降 %d 个" % len(drop), flush=True)
    for dd, base, addr, h0, h1 in drop[:15]:
        print("   base %-6d %x  hp %d → %d (−%d)" % (base, addr, h0, h1, dd), flush=True)

    ga, gb = collections.defaultdict(set), collections.defaultdict(set)
    for _, (base, hp, k) in A.items():
        ga[base].add(hp)
    for _, (base, hp, k) in B.items():
        gb[base].add(hp)
    for base in sorted(set(ga) | set(gb)):
        if ga.get(base, set()) != gb.get(base, set()):
            print("   base %-6d %s → %s" % (base, sorted(ga.get(base, set()))[:5],
                                             sorted(gb.get(base, set()))[:5]), flush=True)
    cli.close()
    rd.close()
    return 0 if drop else 1


if __name__ == "__main__":
    sys.exit(main())
