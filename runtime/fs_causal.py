"""因果判活：打一发技能，找出 hp 真的变了的 FighterState。

取代「两拍签名不同」的判据 —— 签名会因为无关字段（GC 标记、时间戳）变化而误判，
也会因为恰好没变而漏判。hp 变化是最强因果证据。

用法（训练场里跑）：
    py fs_causal.py --dur 60 --hz 3
"""
import sys, os, time, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3


def read_all(rd, sch, segs, quiet=True):
    """把段读回来，解出全部 good 候选：返回 {addr: dict}。"""
    out = {}
    for a, b, mb in segs:
        buf = P3._read_seg(rd, a, b)
        for s in FX.msg_starts(buf, a, limit=2000):
            d, k = P3._dec_at(buf, a, s, sch)
            if P3.good(d):
                out[s] = d
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=60.0)
    ap.add_argument("--hz", type=float, default=3.0)
    ap.add_argument("--wide", action="store_true", help="除热段外也扫其余大段")
    ap.add_argument("--act", type=int, default=10, help="用来制造 hp 变化的动作（10=skill1）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()
    rd = NR.Reader()
    segs = FX.segs_hot(rd, strict=True)
    if a.wide:
        allsegs = FX.segs_hot(rd, strict=False)
        rest = [s for s in allsegs
                if not (s[0] <= FX.HOT_SEG[0] and s[1] >= FX.HOT_SEG[1])]
        segs = segs + rest
    print("[causal] 段 %d 个 / %.0f MB" % (len(segs), sum(s[2] for s in segs)), flush=True)

    base = read_all(rd, sch, segs)
    print("[causal] 首轮 good 候选 %d 个" % len(base), flush=True)
    for s, d in list(base.items())[:12]:
        print("   0x%x cid=%s hp=%s" % (s, d.get("char_id"), d.get("hp")), flush=True)

    # 打一发技能（打到木桩 → 木桩 hp 变；我方若被打也会变）
    import nrtnet
    cli = nrtnet.ActClient()
    prev = base
    hits = {}                      # addr -> 累计变化次数
    t0 = time.time()
    n_shot = 0
    while time.time() - t0 < a.dur:
        try:
            cli.send("act1 %d" % a.act)
        except Exception as e:
            print("[causal] 注入异常", e, flush=True)
        n_shot += 1
        time.sleep(1.0 / max(0.5, a.hz))
        cur = read_all(rd, sch, segs, quiet=True)
        for s, d in cur.items():
            p = prev.get(s)
            if not p:
                continue
            hp0, hp1 = p.get("hp"), d.get("hp")
            if isinstance(hp0, (int, float)) and isinstance(hp1, (int, float)) and abs(hp1 - hp0) > 1:
                hits[s] = hits.get(s, 0) + 1
                print("   ★ 0x%x cid=%s hp %s → %s（第 %d 次）"
                      % (s, d.get("char_id"), hp0, hp1, hits[s]), flush=True)
        # 顺手统计：有变化的签名（不限 hp）
        moved = sum(1 for s, d in cur.items()
                    if s in prev and P3._sig_live(d) != P3._sig_live(prev[s]))
        if moved:
            print("   第 %d 拍：签名变化 %d 个 / hp 变化累计 %d 个"
                  % (n_shot, moved, len(hits)), flush=True)
        prev = cur
    cli.close()

    print("\n[causal] 打了 %d 发，hp 变过的对象 %d 个" % (n_shot, len(hits)), flush=True)
    for s, c in sorted(hits.items(), key=lambda x: -x[1]):
        d = prev.get(s) or base.get(s) or {}
        print("   0x%x  变化 %d 次  cid=%s  hp=%s  字段 %d"
              % (s, c, d.get("char_id"), d.get("hp"), len(d)), flush=True)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as f:
            for s, c in hits.items():
                f.write(json.dumps({"addr": "0x%x" % s, "changes": c,
                                    "cid": (prev.get(s) or {}).get("char_id"),
                                    "fields": len(prev.get(s) or {})},
                                   ensure_ascii=False) + "\n")
        print("[causal] 写出", a.out, flush=True)
    rd.close()
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
