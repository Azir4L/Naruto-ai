# -*- coding: utf-8 -*-
"""看一眼「人类采集」和「现有语料」的差别 —— 用数字回答"我这局打的有用吗"。

判据（都是项目里已经验证过的口径）：
  * still 占比：机械采集约 33~81%，真人对打应显著更低（>70% 说明在站桩）
  * 按钮类动作占比：人类一局应有大量 attack/skill，机械采集只有 3~5%
  * 动作多样性：一局里出现过的动作种类数（人类应覆盖走位 + 起手 + 连招）

用法（naruto-ai/ 下）：
    py -u scripts/human_stats.py
    py -u scripts/human_stats.py --files .tmp/_humanonly.txt
"""
import argparse
import collections
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAP = os.path.join(ROOT, ".cap")
MOVE = set(range(0, 9))
STILL = 8

_MOVE_NAMES = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
_BTN_NAMES = ["attack", "skill1", "skill2", "skill3", "substitute", "extra",
              "summon", "scroll"]
_COMBO = ["c1a", "c1c2", "c2a", "c3c2", "c3a"]
_HOLD = ["ult_a", "ult_b", "ult_c", "c1La", "c3La"]
NAME2IDX = {nm: i for i, nm in enumerate(_MOVE_NAMES + ["still"] + _BTN_NAMES
                                        + _COMBO + _HOLD)}


def scan(paths):
    n = 0
    dist = collections.Counter()
    files = 0
    nan_obs = 0
    for fn in paths:
        p = fn if os.path.isabs(fn) else os.path.join(CAP, os.path.basename(fn))
        if not os.path.exists(p) or os.path.getsize(p) == 0:
            continue
        files += 1
        with open(p, "r", encoding="utf-8", errors="replace") as f:
            for ln in f:
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                a = r.get("action")
                if a is None:
                    continue
                # 旧批次里 action 有时是名字字符串（"skill3"），统一折算成索引
                if isinstance(a, str):
                    a = NAME2IDX.get(a)
                    if a is None:
                        continue
                n += 1
                dist[int(a)] += 1
                ob = r.get("obs") or ()
                if any(v is None for v in ob):
                    nan_obs += 1
    return files, n, dist, nan_obs


def report(title, files, n, dist, nan_obs):
    if n == 0:
        print("%-14s 没有样本" % title)
        return
    still = dist.get(STILL, 0)
    move = sum(dist.get(a, 0) for a in range(0, 8))
    btn = sum(v for a, v in dist.items() if a >= 9)
    kinds = len([a for a in dist if dist[a] > 0])
    print("%-14s 文件 %3d  样本 %6d" % (title, files, n))
    print("%-14s   站桩(still) %5.1f%%   走位 %5.1f%%   出招 %5.1f%%   动作种类 %d"
          % ("", 100.0 * still / n, 100.0 * move / n, 100.0 * btn / n, kinds))
    if nan_obs:
        print("%-14s   坐标失效行 %d（%.1f%%）" % ("", nan_obs, 100.0 * nan_obs / n))
    top = dist.most_common(8)
    print("%-14s   最多的动作 %r" % ("", top))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--files", default=None, help="只统计清单里的文件")
    a = ap.parse_args()

    if a.files:
        with open(a.files, "r", encoding="utf-8-sig") as f:
            names = [x.strip() for x in f if x.strip()]
        hs = [x for x in names if os.path.basename(x).startswith("hteach-")]
        bs = [x for x in names if not os.path.basename(x).startswith("hteach-")]
    else:
        allf = [fn for fn in sorted(os.listdir(CAP)) if fn.endswith(".jsonl")]
        hs = [x for x in allf if x.startswith("hteach-")]
        # 「旧语料」优先按训练清单取 —— .cap 里还有 bc_act/临场探针那类只含按钮的
        # 小文件，按名字排序会把它们排前面，统计出来的比例完全不代表主池。
        man = os.path.join(ROOT, ".tmp", "_all380.txt")
        if os.path.exists(man):
            with open(man, "r", encoding="utf-8-sig") as f:
                bs = [x.strip() for x in f if x.strip()]
        else:
            bs = [x for x in allf if not x.startswith("hteach-")]

    print("[stats] .cap 下：人类文件 %d，其它文件 %d" % (len(hs), len(bs)))
    print()
    # 旧池只抽 12 个文件（每个几千行），足够看比例，不必全读 24 MB x 380
    # 抽样要挑大文件：小文件多是几天前的探针，几百行不到，比例不具代表性
    def _sz(x):
        p = os.path.join(CAP, os.path.basename(x))
        return os.path.getsize(p) if os.path.exists(p) else 0

    samp = sorted(bs, key=_sz, reverse=True)[:6]
    print("[stats] 旧语料抽样（按体积取前 6）: %s" % ", ".join(
        "%s(%.1f MB)" % (os.path.basename(x), _sz(x) / 1048576.0) for x in samp))
    print()
    report("人类(hteach)", *scan(hs))
    report("旧语料(抽样)", *scan(samp))
    print()
    print("怎么看：站桩越低、出招越高 = 这局越像真人；")
    print("        旧语料站桩 33~81%、出招 3~5%，人类这一局应该明显反过来。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
