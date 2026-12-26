# -*- coding: utf-8 -*-
"""把「人类采集文件」并进实验清单，产出一份 build_bc_atk 能吃的 --files 清单。

为什么需要它：
  scripts/pipeline.py 的 default_manifest() 优先复用 .tmp/_all380.txt（380 个旧文件），
  新采的 .cap/hteach-*.jsonl 不会自动进去 —— 否则每轮实验的文件集合会漂移，
  和 baseline.json 的 Δ 就没法比了。所以「加人类数据」必须是显式动作。

用法（naruto-ai/ 下）：
    py -u scripts/human_pool.py                  # -> .tmp/_human.txt（旧池 + 全部 hteach）
    py -u scripts/human_pool.py --only-human     # -> .tmp/_humanonly.txt（只人类）
    py -u scripts/human_pool.py --tag h1         # 自定义输出名

清单格式约束（踩过的坑）：纯 basename、无 BOM、不能有 0 字节文件。
"""
import argparse
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
CAP = os.path.join(ROOT, ".cap")
TMP = os.path.join(ROOT, ".tmp")
BASE = os.path.join(TMP, "_all380.txt")
PAT = "hteach-"


def base_files():
    if os.path.exists(BASE):
        with open(BASE, "r", encoding="utf-8-sig") as f:
            return [ln.strip() for ln in f if ln.strip()]
    out = []
    for fn in sorted(os.listdir(CAP)):
        if fn.endswith(".jsonl") and not fn.startswith(PAT):
            p = os.path.join(CAP, fn)
            if os.path.getsize(p) > 0:
                out.append(fn)
    return out


def human_files():
    if not os.path.isdir(CAP):
        return []
    out = []
    for fn in sorted(os.listdir(CAP)):
        if fn.startswith(PAT) and fn.endswith(".jsonl"):
            p = os.path.join(CAP, fn)
            if os.path.getsize(p) > 0:
                out.append(fn)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--only-human", action="store_true")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--show", action="store_true",
                    help="只列出最近的 hteach 文件与行数（给 .cmd 用，避免 %% 在批处理里被展开）")
    a = ap.parse_args()

    if a.show:
        hs = human_files()
        hs.sort(key=lambda fn: os.path.getmtime(os.path.join(CAP, fn)))
        print("[show] 最近 %d 个采集文件：" % len(hs))
        for fn in hs[-8:]:
            p = os.path.join(CAP, fn)
            try:
                n = sum(1 for ln in open(p, "r", encoding="utf-8", errors="replace")
                        if ln.strip())
            except OSError:
                n = -1
            print("   %-45s %5d 行   %.1f KB"
                  % (fn, n, os.path.getsize(p) / 1024.0))
        if not hs:
            print("   （还没有 hteach-*.jsonl）")
        return 0

    hs = human_files()
    bs = [] if a.only_human else base_files()
    # 去重且保序：base 在前，人类文件追加在后
    seen, out = set(), []
    for fn in bs + hs:
        if fn not in seen:
            seen.add(fn)
            out.append(fn)

    name = a.tag or ("_humanonly" if a.only_human else "_human")
    dst = os.path.join(TMP, name + ".txt")
    os.makedirs(TMP, exist_ok=True)
    with open(dst, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(out) + "\n")

    nrow = 0
    for fn in hs:
        with open(os.path.join(CAP, fn), "r", encoding="utf-8", errors="replace") as f:
            nrow += sum(1 for ln in f if ln.strip())

    print("[pool] 旧池 %d + 人类 %d = %d 个文件" % (len(bs), len(hs), len(out)))
    print("[pool] 人类样本行 %d" % nrow)
    print("[pool] -> %s" % dst)
    if not hs:
        print("[pool] ⚠ 还没有 hteach-*.jsonl，先跑 scripts\\collect_human.cmd")
    return 0


if __name__ == "__main__":
    sys.exit(main())
