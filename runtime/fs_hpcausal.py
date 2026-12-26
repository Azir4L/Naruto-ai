"""用 hp 因果在全段找**逐帧更新**的 FighterState（唯一可靠判据）。

为什么必须换判据：地址会漂移、段里有大量静态副本，任何「两拍签名不同」的判据
都会被静态副本骗过。hp 是唯一不能伪造的量 —— 打一发技能，谁的 hp 真的变了，
谁才是活对象。

流程：
    拍 A（全段解码，记录 (base, addr, hp, L, B)）
    → 打一发 skill1
    → 等 SETTLE
    → 拍 B
    → 找 hp 下降的对象；同时打印「同 base 的 hp 值集合」变化，判断地址漂移情况

用法：
    py fs_hpcausal.py --act 10 --settle 1.6 --mb 8
    py fs_hpcausal.py --act 10 --reps 3     # 连续打三发，抓更多次变化
"""
import sys, os, time, argparse, collections
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3
import nrtnet as NN


def _sc(v):
    if isinstance(v, (list, tuple)):
        return P3._scalar(v) if v else None
    return v


def scan(rd, sch, segs, quiet=True):
    """返回 {addr: (base, hp, L, B, nfields)}，只保留能解成 FighterState 的。"""
    out = {}
    tot_mb = sum(s[2] for s in segs)
    t0 = time.time()
    for a, b, mb in segs:
        try:
            buf = P3._read_seg(rd, a, b)
        except Exception:
            continue
        for s in FX.msg_starts(buf, a, limit=9000):
            d, k = P3._dec_at(buf, a, s, sch)
            if not P3.good(d):
                continue
            cid = _sc(d.get("char_id"))
            if not isinstance(cid, (int, float)):
                continue
            hp = d.get("hp")
            if not isinstance(hp, (int, float)):
                continue
            L = d.get("distance_from_left")
            B = d.get("distance_from_bottom")
            out[s] = (P3.base_of(int(cid)), int(hp),
                      float(L) if isinstance(L, (int, float)) else None,
                      float(B) if isinstance(B, (int, float)) else None,
                      k)
        if not quiet:
            print("   段 %x %.1fMB 累计 %d 对象 %.1fs"
                  % (a, mb, len(out), time.time() - t0), flush=True)
    print("[hp] 扫描 %.0f MB / %d 段 → %d 对象 / %.1fs"
          % (tot_mb, len(segs), len(out), time.time() - t0), flush=True)
    return out


def hp_by_base(snap):
    g = collections.defaultdict(set)
    for addr, (base, hp, L, B, k) in snap.items():
        g[base].add(hp)
    return g


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--settle", type=float, default=1.6)
    ap.add_argument("--mb", type=float, default=8.0, help="只扫 >= 这个大小的段")
    ap.add_argument("--reps", type=int, default=1)
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    segs = FX.segs_hot(rd, strict=False)
    # ★ 关键修复：segs_hot(strict=False) 常常只返回 HOT_SEG 一个段，
    #   所以这里显式用 PF.segs() 取全部匿名大段，再把热点段去重合并。
    big = [(x[0], x[1], round((x[1] - x[0]) / 1048576.0, 1))
           for x in PF.segs(min_mb=a.mb)]
    seen = set()
    merged = []
    for s in list(big) + list(segs):
        if s[0] in seen:
            continue
        seen.add(s[0])
        merged.append(s)
    merged.sort(key=lambda x: -x[2])
    print("[hp] 段 %d 个 / %.0f MB（最小 %.1f MB）"
          % (len(merged), sum(s[2] for s in merged), a.mb), flush=True)

    cli = NN.ActClient()
    allhits = collections.defaultdict(int)
    detail = collections.defaultdict(list)
    for rep in range(a.reps):
        A = scan(rd, sch, merged)
        ga = hp_by_base(A)
        cli.send("act1 %d" % a.act)
        time.sleep(a.settle)
        cli.send("act1 8")
        time.sleep(0.15)
        B = scan(rd, sch, merged)
        gb = hp_by_base(B)

        drop = []
        for addr, (base, hp, L, Bv, k) in A.items():
            nb = B.get(addr)
            if nb and nb[1] < hp - 50:
                drop.append((hp - nb[1], base, addr, hp, nb[1]))
        drop.sort(reverse=True)
        print("\n[hp] 第 %d 轮：同地址 hp 下降 %d 个" % (rep + 1, len(drop)), flush=True)
        for dd, base, addr, h0, h1 in drop[:12]:
            print("   base %-6d %x  hp %d → %d  (−%d)" % (base, addr, h0, h1, dd), flush=True)
            allhits[addr] += 1
            detail[addr].append((base, h0, h1))

        # 地址漂移视角：同 base 的 hp 值集合变了哪些
        drift = []
        for base in set(ga) | set(gb):
            sa, sb = ga.get(base, set()), gb.get(base, set())
            if sa != sb:
                drift.append((base, sorted(sa)[:6], sorted(sb)[:6]))
        print("[hp] 同 base hp 值集合变化的 base %d 个" % len(drift), flush=True)
        for base, sa, sb in drift[:10]:
            print("   base %-6d %s → %s" % (base, sa, sb), flush=True)

    cli.close()
    print("\n[hp] 累计：hp 真变过 %d 个地址" % len(allhits), flush=True)
    if allhits:
        p = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "models", "nn", "hp_live_addrs.json")
        import json
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"pid": int(NR.Reader().pid()), "hits": {
                ("0x%x" % k): {"n": v, "detail": detail[k]} for k, v in allhits.items()}},
                f, ensure_ascii=False, indent=2)
        print("[hp] 写出 %s" % p, flush=True)
    rd.close()
    return 0 if allhits else 1


if __name__ == "__main__":
    sys.exit(main())
