"""无人值守进入模拟挑战并做因果判活扫描。

流程：修炼宝典页 →「开始挑战」→ 选人页「出战」→ 等入场 → 边打边扫。
目的：在**真实战斗**里找出 hp 真的会变的 FighterState 地址（因果判活），
彻底绕开「两拍签名是否不同」这种会被静态副本欺骗的判据。

用法：
    py fs_battle.py --dur 200 --hz 3
"""
import sys, os, time, json, argparse
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrtread as NR
import proto_find as PF
import proto_fast as FX
import proto_pair3 as P3
import relaunch as R
import nrtnet

BTN_START_CHALLENGE = (2080, 1188)   # 修炼宝典页「开始挑战」
BTN_DEPLOY = (2060, 1192)            # 选人页「出战」
BTN_BACK = (56, 420)                 # 结算页「退出」


def snapshot(rd, sch, segs):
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
    ap.add_argument("--dur", type=float, default=200.0, help="战斗内扫描秒数")
    ap.add_argument("--hz", type=float, default=3.0)
    ap.add_argument("--wide", action="store_true", default=True)
    ap.add_argument("--act", type=int, default=10)
    ap.add_argument("--tap", action="store_true", default=True,
                    help="是否自己点开始挑战/出战（关掉就只扫描）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    sch = PF.load_schema()

    if a.tap:
        print("[battle] 点「开始挑战」", flush=True)
        R.tap(*BTN_START_CHALLENGE)
        time.sleep(22)
        print("[battle] 点「出战」", flush=True)
        R.tap(*BTN_DEPLOY)
        print("[battle] 等入场 20 s", flush=True)
        time.sleep(20)

    rd = NR.Reader()
    segs = FX.segs_hot(rd, strict=True)
    if a.wide:
        allsegs = FX.segs_hot(rd, strict=False)
        rest = [s for s in allsegs
                if not (s[0] <= FX.HOT_SEG[0] and s[1] >= FX.HOT_SEG[1])]
        segs = segs + rest
    print("[battle] 段 %d 个 / %.0f MB" % (len(segs), sum(s[2] for s in segs)), flush=True)

    cli = nrtnet.ActClient()
    prev = {}
    hits = {}
    frames = []
    t0 = time.time()
    n = 0
    while time.time() - t0 < a.dur:
        try:
            cli.send("act1 %d" % a.act)
        except Exception as e:
            print("[battle] 注入异常", e, flush=True)
        n += 1
        cur = snapshot(rd, sch, segs)
        if not prev:
            print("[battle] 首轮候选 %d 个" % len(cur), flush=True)
        chg = []
        for s, d in cur.items():
            p = prev.get(s)
            if not p:
                continue
            h0, h1 = p.get("hp"), d.get("hp")
            if isinstance(h0, (int, float)) and isinstance(h1, (int, float)) and abs(h1 - h0) > 1:
                hits[s] = hits.get(s, 0) + 1
                chg.append((s, d.get("char_id"), h0, h1))
        if chg:
            for s, cid, h0, h1 in chg:
                print("   ★ 0x%x cid=%s hp %s → %s（累计 %d）"
                      % (s, cid, h0, h1, hits[s]), flush=True)
        else:
            print("   第 %d 拍：候选 %d / hp 变化 0 / 累计命中 %d"
                  % (n, len(cur), len(hits)), flush=True)
        prev = cur
        time.sleep(max(0.05, 1.0 / max(0.5, a.hz)))
    cli.close()

    print("\n[battle] 扫描 %d 拍，hp 变过的对象 %d 个" % (n, len(hits)), flush=True)
    for s, c in sorted(hits.items(), key=lambda x: -x[1]):
        d = prev.get(s) or {}
        print("   0x%x  变化 %d 次  cid=%s  hp=%s  字段 %d"
              % (s, c, d.get("char_id"), d.get("hp"), len(d)), flush=True)

    # 把「活」的地址存起来，供后续采集直接用
    live = [s for s in hits]
    if live:
        p = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                  "..", "models", "nn", "live_addrs.json")
        with open(p, "w", encoding="utf-8") as f:
            json.dump({"pid": int(R.pid()), "addrs": ["0x%x" % s for s in live],
                       "hits": {("0x%x" % s): hits[s] for s in live}}, f, ensure_ascii=False, indent=2)
        print("[battle] 写出活地址", p, flush=True)
    rd.close()
    return 0 if hits else 1


if __name__ == "__main__":
    sys.exit(main())
