#!/usr/bin/env python
"""离线统计五档 tflite 的「张量名集合」，找出真正能判档的独有串。

为什么需要重新生成
------------------
`nn_tier.py` 里的 MARKERS 是手挑的，实测在实战里出了问题：
`ExpandDims1`（影独占）在内存里 0 命中，而 `Select_1`（暗部独占）只有 2 次
且不伴随其他暗部串 —— 说明手挑的短串既可能被别处命中、也可能因为
flatbuffer 被重写而根本不存在。

本脚本从文件侧生成**完整的名字集合**，并给出：
  1. 每档的张量名总数
  2. 每档相对其他四档的「独占名」（含完整路径，不会被短串串味）
  3. 五档两两差异
输出 models/nn/name_sets.json + models/nn/markers_full.json

用法
----
    py tier_names.py                 # 生成并打印摘要
    py tier_names.py --show 暗部     # 打印某档独占名
"""
import os
import re
import sys
import json
import glob
import argparse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
NN = os.path.join(ROOT, "models", "nn")

PAT = re.compile(rb"[ -~]{8,}")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]
CN = {"xiaren_2": "下忍", "zhongren": "中忍", "shangren": "上忍",
      "anbu": "暗部", "ying": "影"}


def strings_of(path):
    b = open(path, "rb").read()
    out = set()
    for m in PAT.finditer(b):
        s = m.group().decode("ascii", "ignore")
        # 只留模型里的名字：带 actionfight_ppo 前缀的，或两个已知输入名
        if "actionfight_ppo" in s or s in ("state_normalized", "scene_normalized",
                                           "element_normals", "action_mask_fight",
                                           "action_mask_ud", "action_mask_lr"):
            out.add(s)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", default=None)
    a = ap.parse_args()

    sets = {}
    for t in TIERS:
        f = os.path.join(NN, "pata_ai_%s_model.tflite" % t)
        if not os.path.exists(f):
            print("!! 缺文件 %s" % f)
            continue
        sets[t] = strings_of(f)
        print("%-9s %-4s 名字 %4d" % (t, CN[t], len(sets[t])))

    if len(sets) < 2:
        return 1

    # 独占名
    excl = {}
    for t in sets:
        others = set()
        for o in sets:
            if o != t:
                others |= sets[o]
        excl[t] = sorted(sets[t] - others)
        print("%-9s 独占 %4d" % (t, len(excl[t])))

    # 两两差异
    ks = list(sets)
    print("\n=== 两两差异（A 有 B 没有）===")
    for i in range(len(ks)):
        for j in range(i + 1, len(ks)):
            x, y = ks[i], ks[j]
            print("  %-4s/%s: %3d / %3d" % (CN[x], CN[y],
                                             len(sets[x] - sets[y]),
                                             len(sets[y] - sets[x])))

    json.dump({k: sorted(v) for k, v in sets.items()},
              open(os.path.join(NN, "name_sets.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    json.dump(excl, open(os.path.join(NN, "markers_full.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("\n[save] name_sets.json / markers_full.json")

    if a.show:
        key = [k for k in sets if k == a.show or CN[k] == a.show]
        if not key:
            print("!! 未知档 %s" % a.show)
            return 2
        print("\n=== %s 独占名 ===" % a.show)
        for s in excl[key[0]]:
            print("  ", s)
    return 0


if __name__ == "__main__":
    sys.exit(main())
