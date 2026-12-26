"""录像回放期间自动扫内存，找解码后的逐帧输入数组。不看图，全自动。

设计（针对「识图太慢会丢数据」）：
  - 用 R.grab() 的低成本指标判画面状态：motion（相邻帧差）+ std（条带亮度方差）
  - 一旦判定「在播放中」，立即开始多轮扫描，全程不截图给我看
  - 每轮扫描把候选写进 jsonl，最后一次性汇总
  - 扫描目标：长度 ≈ f2 帧数的连续小整数数组（buttons）以及配对的高值数组（arg）

用法：
  py -u replay_watch.py --dur 180 --hz 1.0 --frames 1630
  py -u replay_watch.py --dur 180 --auto-frames     # 自动从 LocalRecord 读帧数
"""
import argparse
import json
import os
import struct
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import relaunch as R                                        # noqa: E402
import nrtread as NR                                        # noqa: E402
import proto_find as PD                                     # noqa: E402
from replay_dec import load_record, walk                    # noqa: E402

CHUNK = 256 * 1024
OUT = os.path.join(HERE, "..", "models", "replay_watch.jsonl")


def frames_from_record(path):
    """从录像文件拿每个回合的帧数 f2。"""
    b, _ = load_record(path)
    top = walk(b)
    f3 = [v for f, wt, v in top if f == 3]
    if not f3:
        return []
    out = []
    for f, wt, v in walk(f3[0]):
        if f != 1:
            continue
        inner = walk(v)
        n = [x for ff, ww, x in inner if ff == 2]
        if n:
            out.append(int(n[0]))
    return out


def screen_state():
    """低成本画面判据：返回 (motion, std)。"""
    try:
        a = R.grab()
        time.sleep(0.12)
        b = R.grab()
        mo = float(abs(a.astype("float32") - b.astype("float32")).mean())
        st = float(a[864:1080, 896:1664].std())
        return mo, st
    except Exception as e:
        return -1.0, -1.0


def segs(rd, min_mb):
    out = [(lo, hi, (hi - lo) / 1048576.0) for lo, hi in PD.segs(min_mb=min_mb)]
    out.sort(key=lambda x: -x[2])
    return out


def read_seg(rd, lo, hi):
    buf = bytearray()
    a = lo
    while a < hi:
        n = min(CHUNK, hi - a)
        try:
            buf += rd.block_bin(a, n)
        except Exception:
            break
        a += n
    return bytes(buf)


def scan_u8(buf, base, nwant, tol=0.35, vmax=96):
    """找长度 ≈ nwant 的连续 0..vmax 字节窗口（buttons 数组）。"""
    lo = int(nwant * (1 - tol))
    hi = int(nwant * (1 + tol))
    n = len(buf)
    hits = []
    i = 0
    while i + lo <= n:
        j = i
        while j < n and j - i < hi and buf[j] <= vmax:
            j += 1
        run = j - i
        if lo <= run <= hi:
            vals = buf[i:j]
            ent = Counter(vals).most_common(1)[0][1] / float(run)
            if 0.02 <= ent <= 0.90:
                hits.append({"addr": base + i, "run": run, "elem": "u8",
                             "ent": round(ent, 4), "uniq": len(set(vals)),
                             "head": list(vals[:16])})
        i = j + 1 if j > i else i + 1
    return hits


def scan_i16(buf, base, nwant, tol=0.35, vmax=0x2000):
    """找 int16 版本的 arg 数组。"""
    if len(buf) % 2:
        buf = buf[:len(buf) - 1]
    arr = memoryview(buf).cast("h")
    lo = int(nwant * (1 - tol))
    hi = int(nwant * (1 + tol))
    n = len(arr)
    hits = []
    i = 0
    while i + lo <= n:
        j = i
        while j < n and j - i < hi and -vmax <= arr[j] <= vmax:
            j += 1
        run = j - i
        if lo <= run <= hi:
            vals = list(arr[i:j])
            ent = Counter(vals).most_common(1)[0][1] / float(run)
            if 0.02 <= ent <= 0.90:
                hits.append({"addr": base + i * 2, "run": run, "elem": "i16",
                             "ent": round(ent, 4), "uniq": len(set(vals)),
                             "head": vals[:16]})
        i = j + 1 if j > i else i + 1
    return hits


def round_scan(rd, nwant, min_mb, top=6):
    sl = segs(rd, min_mb)
    allh = []
    for lo, hi, mb in sl:
        buf = read_seg(rd, lo, hi)
        if not buf:
            continue
        allh += scan_u8(buf, lo, nwant)
        allh += scan_i16(buf, lo, nwant)
        if len(allh) > 400:
            break
    allh.sort(key=lambda h: (-h["uniq"], -h["run"]))
    return allh[:top], sum(x[2] for x in sl)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dur", type=float, default=180.0)
    ap.add_argument("--hz", type=float, default=1.0)
    ap.add_argument("--frames", type=int, default=0)
    ap.add_argument("--record", default="", help="从该录像文件自动读帧数")
    ap.add_argument("--mb", type=float, default=8.0)
    ap.add_argument("--top", type=int, default=6)
    ap.add_argument("--out", default=OUT)
    a = ap.parse_args()

    want = a.frames
    if a.record:
        fs = frames_from_record(a.record)
        print("[watch] %s 回合帧数: %s" % (os.path.basename(a.record), fs))
        if fs and not want:
            want = max(fs)
    if not want:
        want = 1630
    print("[watch] 目标帧数 %d，时长 %.0fs，%0.1f Hz" % (want, a.dur, a.hz))

    NR.reset_reader()
    rd = NR.Reader()
    print("[watch] pid=%s" % rd.pid())

    t0 = time.time()
    n = 0
    played = 0
    with open(a.out, "w", encoding="utf-8") as f:
        while time.time() - t0 < a.dur:
            mo, st = screen_state()
            inplay = (mo > 3.0) or (st > 30.0)
            if inplay:
                played += 1
            n += 1
            hs, mb = round_scan(rd, want, a.mb, a.top)
            rec = {"t": round(time.time() - t0, 2), "motion": round(mo, 2),
                   "std": round(st, 1), "inplay": inplay,
                   "scanned_mb": round(mb, 1), "hits": hs}
            f.write(json.dumps(rec, ensure_ascii=False) + "\n")
            f.flush()
            print("  t=%5.1fs motion=%6.2f std=%5.1f %s 候选 %d"
                  % (rec["t"], mo, st, "▶播放中" if inplay else "  静止", len(hs)))
            time.sleep(max(0.0, 1.0 / a.hz))

    print("\n[watch] %d 轮 / %d 轮判定在播放中 → %s" % (n, played, a.out))
    # 汇总：出现次数最多的候选地址
    seen = Counter()
    for line in open(a.out, encoding="utf-8"):
        for h in json.loads(line)["hits"]:
            seen[(h["addr"], h["elem"], h["run"])] += 1
    print("[watch] 候选地址出现频次 top %d:" % a.top)
    for (ad, el, run), k in seen.most_common(a.top):
        print("   0x%-14x %-3s run=%-5d x%d" % (ad, el, run, k))


if __name__ == "__main__":
    main()
