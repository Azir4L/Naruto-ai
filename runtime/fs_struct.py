"""在训练场挖 C++ fighter 结构体的**真实字段偏移**（血量表周围，活的）。

背景：官方 FighterState protobuf 在实战里不常驻（全域大段 + 552 MB 小段 + 字节差分 / 字段级
两拍差分 / hp 因果 / varint 盲扫全部判死）。但训练场的 C++ fighter 结构体**是活的**：
    table + 0x18 = cur_hp (int32)
    table + 0x20 = max_hp (int32)
    指纹 {+0x0F8:124238, +0x100:256, +0x198:1, +0x1B8:65792}

做法：
  1) 以血量表基址为中心取 ±SPAN 字节（self / opp 各一份）
  2) 按 HZ 连拍，期间注入 8 段动作
  3) 对每个 4 字节偏移统计 uniq / chg，并给出「每段首末值差」
  4) 输出里能直接看到「哪个偏移在 D 段单调增、A 段单调减」= 朝向/速度类字段

用法：
    py fs_struct.py --dur 24 --hz 8
    py fs_struct.py --side opp
    py fs_struct.py --dump            # 只打印一次结构体 dump
"""
import sys, os, time, argparse, struct, json
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import numpy as np
import nrtread as NR
import nrtnet as NN
import htable as HT

# tag -> (动作序列 [(idx, 秒)], 该段要看的量)
SEGS = [
    ("still",  [(8, 2.5)]),
    ("D",      [(2, 2.5)]),      # +x
    ("A",      [(6, 2.5)]),      # -x
    ("N",      [(0, 2.5)]),      # +y+z
    ("S",      [(4, 2.5)]),      # -y-z
    ("sk1",    [(10, 0.15), (8, 2.35)]),
    ("atk",    [(9, 2.5)]),
    ("still2", [(8, 2.5)]),
]


def _open_reader(timeout=20.0):
    NR.reset_reader()
    return NR.Reader()


def _f32(v):
    return struct.unpack("<f", struct.pack("<i", int(v)))[0]


def dump(base, span, rd):
    lo, n = base - span, 2 * span
    buf = bytes(rd.block_bin(lo, n))
    i32 = np.frombuffer(buf, dtype=np.int32)
    for i in range(0, len(i32), 4):
        off = i * 4 - span
        cells = []
        for v in i32[i:i + 4]:
            f = _f32(v)
            cells.append("%-11d(%-10.3f)" % (int(v), f) if (f == f and 1e-6 < abs(f) < 1e9)
                         else "%-11d(%-10s)" % (int(v), "-"))
        print("  %+05x  %s" % (off, " ".join(cells)))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--side", default="self", choices=["self", "opp"])
    ap.add_argument("--base", default="", help="直接给基址（优先于 --side），可从 pos_field.json 取")
    ap.add_argument("--span", type=lambda s: int(s, 0), default=0x600)
    ap.add_argument("--hz", type=float, default=8.0)
    ap.add_argument("--dur", type=float, default=22.0)
    ap.add_argument("--dump", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    d = HT.load_side()
    if not d:
        print("[struct] 没有 hp_side.json，先跑 py htable.py --probe")
        return 2
    if a.base:
        base = int(a.base, 0)
        d = dict(d); d.setdefault("pid", 0)
    else:
        base = int(d[a.side])
    span = a.span
    lo, n = base - span, 2 * span
    print("[struct] %s base=%x  窗口 %x..%x (%d B)  pid=%s"
          % (a.side, base, lo, lo + n, n, d.get("pid")), flush=True)

    rd = _open_reader()
    if rd.pid() != int(d.get("pid") or 0):
        print("[struct] pid 不一致：reader=%s json=%s" % (rd.pid(), d.get("pid")))

    if a.dump:
        dump(base, span, rd)
        rd.close()
        return 0

    cli = NN.ActClient()
    frames, tags = [], []
    period = max(0.05, 1.0 / a.hz)
    ok = 0
    try:
        for tag, acts in SEGS:
            t_end = time.time() + acts[-1][1] if len(acts) == 1 else None
            total = sum(s for _, s in acts)
            t_end = time.time() + total
            ai = 0
            seg_t = time.time()
            while time.time() < t_end:
                while ai < len(acts) - 1 and time.time() - seg_t >= sum(s for _, s in acts[:ai + 1]):
                    ai += 1
                cli.send("act1 %d" % acts[ai][0])
                try:
                    buf = bytes(rd.block_bin(lo, n))
                    frames.append(np.frombuffer(buf, dtype=np.int32).copy())
                    tags.append(tag)
                    ok += 1
                except Exception as e:
                    print("   [%s] 读失败 %s: %s" % (tag, type(e).__name__, e), flush=True)
                    try:
                        rd.close(); rd = _open_reader()
                    except Exception:
                        pass
                time.sleep(period)
            print("   [%s] 段完  累计 %d 拍" % (tag, len(frames)), flush=True)
    finally:
        try:
            cli.send("act1 8")
        except Exception:
            pass
        cli.close()

    if len(frames) < 8:
        print("[struct] 帧太少（%d），放弃" % len(frames))
        rd.close()
        return 1

    X = np.vstack(frames)
    T, K = X.shape
    tag_arr = np.array(tags)
    order = [t for t, _ in SEGS if t in set(tags)]
    print("\n[struct] %d 拍 × %d 个 int32  (段: %s)" % (T, K, " ".join(order)), flush=True)

    rows = []
    for i in range(K):
        col = X[:, i]
        if col.min() == col.max():
            continue
        chg = int(np.count_nonzero(col[1:] != col[:-1]))
        rows.append((chg, len(np.unique(col)), i, col))
    rows.sort(key=lambda r: (-r[0], -r[1]))
    print("[struct] 会变的偏移 %d / %d，按变化次数排序（前 50）：" % (len(rows), K), flush=True)
    print("  %-7s %-6s %-5s %-5s %s" % ("off", "chg", "uniq", "kind", "样本值"), flush=True)
    for chg, uniq, i, col in rows[:50]:
        off = i * 4 - span
        vals = list(dict.fromkeys(int(v) for v in col))[:8]
        f0 = _f32(col[0])
        kind = "f32" if (f0 == f0 and 1e-3 < abs(f0) < 1e5) else ("i32" if abs(int(col[0])) > 64 else "enum")
        print("  %-7s %-6d %-5d %-5s %s"
              % ("%+05x" % off, chg, uniq, kind, " ".join(str(v) for v in vals)), flush=True)

    print("\n[struct] 各段首末值差（只列移动/技能段里变过的偏移，前 40）：", flush=True)
    hits = 0
    for chg, uniq, i, col in rows[:40]:
        off = i * 4 - span
        parts = []
        for tag in ("D", "A", "N", "S", "sk1", "atk"):
            m = tag_arr == tag
            if m.sum() < 2:
                continue
            v0, v1 = int(col[m][0]), int(col[m][-1])
            if v0 != v1:
                parts.append("%s:%d→%d" % (tag, v0, v1))
        if parts:
            hits += 1
            print("  %+05x  %s" % (off, "   ".join(parts)), flush=True)
    if not hits:
        print("  （无：说明这 ±0x%x 窗口里没有随动作变化的字段）" % span, flush=True)

    out = a.out or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                "..", "models", "nn", "struct_%s.json" % a.side)
    keep = [{"off": "0x%x" % (i * 4 - span), "chg": int(chg), "uniq": int(uniq),
             "samples": [int(v) for v in list(dict.fromkeys(int(x) for x in col))[:16]]}
            for chg, uniq, i, col in rows[:240]]
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"pid": rd.pid(), "side": a.side, "base": "0x%x" % base,
                   "span": span, "frames": int(T), "tags": order,
                   "changing": keep}, f, ensure_ascii=False, indent=2)
    print("\n[struct] 写出 %s" % out, flush=True)
    rd.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
