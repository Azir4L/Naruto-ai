# -*- coding: utf-8 -*-
"""P0-4 离线对齐体检：把 live-*.input.jsonl 的按下时刻对齐到主文件帧，
并与 aid 决策段起点比较，量出真实的「按键 → 动作段」延迟和长按分布。

用法：
  py -u scripts/live_input_report.py                 # 扫 .cap/live/live-*.jsonl
  py -u scripts/live_input_report.py --glob ".cap/live/live-20261214*.jsonl"
  py -u scripts/live_input_report.py --file .cap/live/live-xxx.jsonl
"""
import argparse
import glob
import json
import os
import sys
from collections import Counter

_HERE = os.path.dirname(os.path.abspath(__file__))
_ROOT = os.path.dirname(_HERE)
sys.path.insert(0, os.path.join(_ROOT, "runtime"))
sys.path.insert(0, _HERE)

import live_input as LI

try:
    from live_to_npz import AID_ACT, AID_HURT
except Exception:
    AID_ACT, AID_HURT = {}, set()
ACT_TO_AID = {}
for _aid, _act in AID_ACT.items():
    ACT_TO_AID.setdefault(int(_act), int(_aid))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default=".cap/live/live-*.jsonl")
    ap.add_argument("--file", default=None)
    ap.add_argument("--max-lag", type=float, default=0.6,
                    help="按键→aid 段起点的最大可接受延迟（秒），超出记 unmatched")
    a = ap.parse_args()
    files = [a.file] if a.file else sorted(glob.glob(os.path.join(_ROOT, a.glob)))
    files = [f for f in files if not f.endswith(".input.jsonl")]
    n_sess = n_with_in = 0
    lags = []
    long_cnt = 0
    act_cnt = 0
    per_act = Counter()
    mapped_vals = set(AID_ACT.values())
    mapped_cnt = 0
    for p in files:
        ip = p[:-6] + ".input.jsonl" if p.endswith(".jsonl") else p + ".input.jsonl"
        if not os.path.exists(ip):
            continue
        meta, events = LI.load_input_file(ip)
        if not meta.get("_input_meta"):
            continue
        rows = []
        try:
            with open(p, encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if not line:
                        continue
                    r = json.loads(line)
                    if "t" in r and "aid" in r:
                        rows.append(r)
        except Exception:
            continue
        if not rows:
            continue
        n_with_in += 1
        acts = [e for e in events if e.get("k") == "act"]
        act_cnt += len(acts)
        mapped_cnt += sum(1 for e in acts if e.get('act') in mapped_vals)
        long_cnt += sum(1 for e in acts if e.get("long"))
        rt = [float(r["t"]) for r in rows]
        al = LI.align_frames(rt, acts, kinds=("act",))
        # aid 段起点（同 rd 内 aid 变化的第一拍）
        seg_starts = []
        prev_key = None
        for i, r in enumerate(rows):
            aid = (r.get("aid") or [None])[0]
            key = (r.get("rd"), aid)
            if key != prev_key:
                if aid in AID_ACT:
                    seg_starts.append((i, float(r["t"]), AID_ACT[aid]))
                prev_key = key
        for x in al:
            act = x.get("act")
            per_act[act] += 1
            cand = [s for s in seg_starts if s[2] == act and abs(s[1] - x["t"]) <= a.max_lag]
            if cand:
                s = min(cand, key=lambda z: abs(z[1] - x["t"]))
                lags.append(s[1] - x["t"])
        print("[%s] 行=%d 动作事件=%d 长按=%d  侧车=%s"
              % (os.path.basename(p), len(rows), len(acts),
                 sum(1 for e in acts if e.get("long")), os.path.basename(ip)))
    n_sess = len(files)
    if n_with_in == 0:
        print("检查 %d 个主文件，0 个带侧车输入（新采集器还没录到带按键的局）" % n_sess)
        return
    lags_sorted = sorted(lags)
    n = len(lags_sorted)
    def pct(q):
        return round(lags_sorted[min(n - 1, int(n * q))] * 1000.0, 1) if n else None
    print("—— 汇总 ——")
    print("带侧车对局=%d  动作事件=%d（可映射 aid=%d，走位/其它=%d）长按=%d  aid 匹配=%d/%d（可映射口径）"
          % (n_with_in, act_cnt, mapped_cnt, act_cnt - mapped_cnt, long_cnt, n, mapped_cnt))
    if n:
        print("按键→aid 段起点延迟 ms: p50=%s p90=%s p95=%s max=%s  负值(%d)表示 aid 早于按键"
              % (pct(0.5), pct(0.9), pct(0.95), round(lags_sorted[-1] * 1000.0, 1),
                 sum(1 for z in lags if z < 0)))
    print("每动作事件数（act:计数）:", dict(sorted(per_act.items())))


if __name__ == "__main__":
    main()
