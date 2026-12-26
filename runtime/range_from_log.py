#!/usr/bin/env python
"""range_from_log.py —— 从采集日志反推每个槽位的统计射程。

## 为什么不直接跑 range_stat.py

`range_stat.py` 每发都要「复位 → 召唤 → 走到目标距离 → 打」，一发 ~4 秒，
9 个槽位 × 6 档 × 4 重复 = 216 发 ≈ 15 分钟，而且**每局只能测一个技能**。

采集日志里本来就有「每次攻击时的真实距离 + 有没有打中」——
`autoplay.py --explore 1` 会主动把距离铺到 0.6~2.4 全区间，
所以**打完一次采集，所有槽位的射程可以一起反推出来**，零额外设备时间。

## 判据

对每个动作名，把所有样本按距离分桶（`BUCKET=0.30`），算出每桶命中率：

    reliable = 命中率 >= 0.8 的最远桶中心     ← 「这个距离以内基本必中」
    edge     = 0.2 < 命中率 < 0.8 的第一个桶   ← 边界区
    dead     = 命中率 <= 0.2 的第一个桶         ← 这个距离以外基本打不中

命中真值来自 `rec["hit"]`（`dmg > HIT_EPS`，由 `autoplay.py` 每步现读内存算出来），
不是靠日志里的 reward 反推 —— reward 里混了节奏惩罚，不能用。

## 用法

    py range_from_log.py --glob "../.cap/teach-*.jsonl"
    py range_from_log.py --glob "../.cap/teach-*.jsonl" --merge   # 回写 range_cal.json
    py range_from_log.py --min-n 3                                # 每桶至少 3 样本才算数
"""
import argparse
import glob
import json
import os

HERE = os.path.dirname(os.path.abspath(__file__))
BUCKET = 0.30
HIT_EPS = 0.0015


def load_rows(pattern):
    rows, files = [], []
    for p in sorted(glob.glob(pattern)):
        n0 = len(rows)
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            a = r.get("aname")
            # move_* 是走位、still 是前摇保持，两者都不是攻击动作。
            # 早期版本只排除 move_，把 still 也算进射程统计，
            # 结果 still 白拿命中、把可靠射程算成 None。
            if not a or str(a).startswith("move_") or a == "still":
                continue
            loc = r.get("loc") or {}
            d = loc.get("dist")
            if d is None:
                continue
            rows.append({"act": a, "d": float(d), "hit": bool(r.get("hit")),
                         "dmg": float(r.get("dmg") or 0.0)})
        if len(rows) > n0:
            files.append((os.path.basename(p), len(rows) - n0))
    return rows, files


def bucket_of(d):
    return round(round(d / BUCKET) * BUCKET, 2)


def curve(rows, min_n=2):
    by = {}
    for r in rows:
        by.setdefault(bucket_of(r["d"]), []).append(r)
    out = []
    for b in sorted(by):
        rs = by[b]
        if len(rs) < min_n:
            continue
        hits = sum(1 for x in rs if x["hit"])
        out.append({"d": b, "n": len(rs), "hits": hits,
                    "rate": round(hits / float(len(rs)), 3),
                    "dmg": round(sum(x["dmg"] for x in rs) / len(rs), 4)})
    return out


def analyse(rows, min_n=2, rate_good=0.8, rate_bad=0.2):
    """返回 {act: {reliable, edge, dead, n, hits, curve}}。"""
    by = {}
    for r in rows:
        by.setdefault(r["act"], []).append(r)
    out = {}
    for act, rs in by.items():
        c = curve(rs, min_n)
        reliable = edge = dead = None
        for e in c:
            if e["rate"] >= rate_good:
                reliable = e["d"]
            elif edge is None and e["rate"] > rate_bad:
                edge = e["d"]
                break
        for e in c:
            if e["rate"] <= rate_bad:
                dead = e["d"]
                break
        out[act] = {"n": len(rs), "hits": sum(1 for x in rs if x["hit"]),
                    "reliable": reliable, "edge": edge, "dead": dead,
                    "curve": c}
    return out


def show(res):
    print("%-8s %5s %5s %9s %7s %7s" % ("act", "n", "hits", "reliable", "edge", "dead"))
    for act, v in sorted(res.items(), key=lambda kv: -kv[1]["n"]):
        print("%-8s %5d %5d %9s %7s %7s"
              % (act, v["n"], v["hits"], v["reliable"], v["edge"], v["dead"]))
    print()
    for act, v in sorted(res.items(), key=lambda kv: -kv[1]["n"]):
        if len(v["curve"]) < 2:
            continue
        print("%s: " % act + "  ".join("%.1f→%.0f%%(n%d)"
                                       % (e["d"], e["rate"] * 100, e["n"])
                                       for e in v["curve"]))


def merge(res, path=None):
    """把推出来的 reliable 写进 range_cal.json 的 _stat，保留原 max_hit。"""
    path = path or os.path.join(HERE, "..", "models", "range_cal.json")
    d = json.load(open(path, encoding="utf-8"))
    sk = d.get("skills", d)
    changed = []
    for act, v in res.items():
        if v["reliable"] is None:
            continue
        node = sk.get(act)
        if not isinstance(node, dict):
            node = {"max_hit": None}
            sk[act] = node
        st = node.setdefault("_stat", {})
        old = st.get("reliable")
        st["reliable"] = v["reliable"]
        st["edge"] = v["edge"]
        st["dead"] = v["dead"]
        st["n"] = v["n"]
        st["src"] = "log"
        if old != v["reliable"]:
            changed.append((act, old, v["reliable"]))
    json.dump(d, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("\n回写 %s，改动 %d 项：" % (os.path.basename(path), len(changed)))
    for act, old, new in changed:
        print("  %-8s %s → %s" % (act, old, new))
    return path


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=os.path.join(HERE, "..", ".cap", "teach-*.jsonl"))
    ap.add_argument("--min-n", type=int, default=2)
    ap.add_argument("--merge", action="store_true")
    ap.add_argument("--out", default="")
    a = ap.parse_args()
    rows, files = load_rows(a.glob)
    if not rows:
        print("没有攻击样本（logs 里全是移动？检查 --explore / 是否打中过）")
        return
    print("读到 %d 个攻击样本，来自 %d 个文件：" % (len(rows), len(files)))
    for name, n in files:
        print("  %-40s %5d" % (name, n))
    print()
    res = analyse(rows, a.min_n)
    show(res)
    p = a.out or os.path.join(HERE, "..", "models", "range_from_log.json")
    json.dump({"summary": res, "files": files}, open(p, "w", encoding="utf-8"),
              ensure_ascii=False, indent=2)
    print("\n->", p)
    if a.merge:
        merge(res)


if __name__ == "__main__":
    main()
