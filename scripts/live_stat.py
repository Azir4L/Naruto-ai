# -*- coding: utf-8 -*-
"""日常采集语料统计：读 .cap/live/index.jsonl + 各局文件，出「够不够训练」的判决。

用法：py -u scripts\live_stat.py            看总览
      py -u scripts\live_stat.py --file X   单局细看（决策点 / dt / CD 活性）
"""
import os, sys, json, glob, argparse, statistics

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
LIVE = os.path.join(_ROOT, ".cap", "live")
AMAP = {4: 9, 38: 10, 37: 11, 39: 12, 46: 13, 41: 15, 40: 16}
NAMES = {9: "普攻", 10: "一技能", 11: "二技能", 12: "奥义", 13: "替身", 15: "通灵", 16: "秘卷"}


def load(p):
    rows, meta, tail = [], None, None
    with open(p, encoding="utf-8") as f:
        for ln in f:
            try:
                o = json.loads(ln)
            except Exception:
                continue
            if "_meta" in o:
                meta = o
            elif "_end" in o:
                tail = o
            else:
                rows.append(o)
    return meta, rows, tail


def summary():
    files = sorted(glob.glob(os.path.join(LIVE, "live-*.jsonl")))
    if not files:
        print("还没有任何采集文件。先双击 scripts\\日常采集.cmd，进一局对局。")
        return
    print("=" * 70)
    print("日常采集语料总览（%d 局）" % len(files))
    print("=" * 70)
    tot_rows = tot_dp = 0
    tot_secs = 0.0
    hzs = []
    for p in files:
        meta, rows, tail = load(p)
        if not rows:
            print("  %-40s 空文件" % os.path.basename(p))
            continue
        ts = [r.get("t") for r in rows if isinstance(r.get("t"), (int, float))]
        dur = (max(ts) - min(ts)) if len(ts) > 1 else 0.0
        hz = len(rows) / dur if dur > 0 else 0.0
        dts = [b - a for a, b in zip(ts, ts[1:]) if b > a]
        dtm = statistics.median(dts) if dts else 0.0
        dp = 0
        prev = None
        for r in rows:
            a = (r.get("aid") or [None])[0]
            if a in AMAP and a != prev:
                dp += 1
            prev = a
        rds = max([r.get("rd") or 1 for r in rows]) if rows else 1
        tot_rows += len(rows); tot_dp += dp; tot_secs += dur
        hzs.append(hz)
        print("  %-30s %5d 拍 %4d 回合  %5.1f s  %5.2f Hz  dt中位 %.3f  决策点 %4d"
              % (os.path.basename(p)[:30], len(rows), rds, dur, hz, dtm, dp))
    print("-" * 70)
    print("合计：%d 拍 / %.1f 分钟 / %d 个决策点" % (tot_rows, tot_secs / 60.0, tot_dp))
    if hzs:
        print("帧率：中位 %.2f Hz（目标 10 Hz；pipeline.py 要 tr≥100 + va≥50）" % statistics.median(hzs))
    print("=" * 70)
    gate = tot_dp
    print("训练准入判断：")
    print("  · 决策点 %d 个 → %s" % (gate, "够跑一轮 pipeline（≥150）" if gate >= 150 else
                                "还不够（pipeline 硬闸 tr≥100 + va≥50，建议 ≥150）"))
    print("  · dt 中位应 ≤ 0.15 s 才算落在 ±133 ms 标签窗口内")
    print("  · 决斗场一局通常 3 回合（rd 1..3），决策点按全部分回合累计")
    print("  · 若某局决策点个位数，多半是那局没真打（挂机 / 准备阶段）")
    print()


def detail(p):
    meta, rows, tail = load(p)
    print("=" * 70)
    print(p)
    if meta:
        print("meta:", json.dumps(meta, ensure_ascii=False))
    if tail:
        print("tail:", json.dumps(tail, ensure_ascii=False))
    print("行数:", len(rows))
    if not rows:
        return
    ts = [r.get("t") for r in rows if isinstance(r.get("t"), (int, float))]
    dts = sorted(b - a for a, b in zip(ts, ts[1:]) if b > a)
    if dts:
        n = len(dts)
        print("dt: 中位 %.4f  p90 %.4f  p99 %.4f  max %.4f"
              % (dts[n // 2], dts[int(n * 0.9)], dts[int(n * 0.99)], dts[-1]))
    from collections import Counter
    c = Counter()
    prev = None
    for r in rows:
        a = (r.get("aid") or [None])[0]
        if a in AMAP and a != prev:
            c[NAMES.get(AMAP[a], AMAP[a])] += 1
        prev = a
    print("决策点分布:", dict(c), " 合计", sum(c.values()))
    # CD 活性
    slots = {}
    for r in rows:
        for k, v in (r.get("cds") or {}).items():
            slots.setdefault(k, []).append(v[0] if v else None)
    print("自己 CD 槽活性（left 取值范围 / 0->正 次数）:")
    for k, xs in slots.items():
        xs2 = [x for x in xs if x is not None]
        if not xs2:
            print("   %-8s 全 None" % k); continue
        jumps = sum(1 for a, b in zip(xs2, xs2[1:]) if (a or 0) <= 0.001 and (b or 0) > 0.001)
        print("   %-8s min %.2f max %.2f  出手 %d 次" % (k, min(xs2), max(xs2), jumps))
    # pos / hp 活性
    for key, lab in (("hp", "hp"), ("pos", "pos")):
        xs = [json.dumps(r.get(key), sort_keys=True) for r in rows if r.get(key)]
        print("%s 唯一值 %d / %d" % (lab, len(set(xs)), len(xs)))
    print("=" * 70)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--file", default=None)
    a = ap.parse_args()
    if a.file:
        p = a.file if os.path.isabs(a.file) else os.path.join(LIVE, a.file)
        detail(p)
    else:
        summary()
