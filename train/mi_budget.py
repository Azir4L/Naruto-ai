# -*- coding: utf-8 -*-
"""逐文件 MI 描述性统计 + 偏斜告警。

## ⚠️ 2026-11-07 晚修正：MI 门槛是伪判据，已降级为「仅供参考」

本文件原来用 `mi < 0.60` 判定「脏批次」。事后检验发现这是**错的门槛**：

    n=163   随机子集 MI = 0.759 ± 0.083
    n=236   随机子集 MI = 0.707 ± 0.061
    n=666   随机子集 MI = 0.580 ± 0.044
    n=1273  随机子集 MI = 0.541 ± 0.024

从**同一合并池随机抽**的子集，MI 随 n 单调下降。所以：

- 「单批 MI 0.63 / 合并 0.505」只是小样本偏差，不是污染证据；
- `MI_GATE=0.60` 实际在惩罚样本少的批次（day4 n=163 MI=0.614 惊险过关，
  day9 n=257 MI=0.549 被判脏），对样本多的批次宽松；
- 多种子受控 A/B 实测：day13 Δ=+0.003、subday Δ=-0.006，**都在噪声内**
  （σ=0.023，2σ=0.046）。

**数据取舍的唯一有效判据是 `ab_multi.py` 的多种子受控 A/B**，不是单批 MI。
详见 `docs/DATA_PROTOCOL.md`。

本文件保留的价值：① 描述每批的动作分布与占比；② KL 偏斜告警（这个是
分布层面的量，不受 n 影响那么大）；③ 给 pipeline 提供一个「这批长什么样」的
概览。**不要再用 mi 值决定要不要某个文件。**

## 三个量

1. `mi`        该文件自己的 MI = H(a) − H(a|dist桶)  ← 仅供描述，不设门槛
2. `kl`        该文件的动作分布 vs 全体动作分布的 KL(P_file ‖ P_all)
3. `w`         该文件在合并后的样本占比

告警线：

- `kl > 2.0` 且 `w > 0.10` → **偏斜批次**，考虑降采样或单独建集
- `n < 50`               → 样本太少，统计不可靠，仅供参考

## 用法

```bash
py train/mi_budget.py                       # 扫全部 teach-*.jsonl
py train/mi_budget.py --glob "*1107*"       # 只看 1107 批
py train/mi_budget.py --json out.json       # 落盘供 pipeline 读
```
"""
import argparse
import collections
import glob
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")

MI_GATE = None        # ★ 已废弃：小样本偏差会让它误判。见文件头说明。
KL_GATE = 2.0         # 高于这个且占比够大 = 偏斜批次
KL_WEIGHT_GATE = 0.10 # 偏斜批次的最小占比（太小就无所谓）
MIN_N = 50            # 样本少于此只作参考


def _H(xs):
    n = len(xs)
    if not n:
        return 0.0
    c = collections.Counter(xs)
    s = 0.0
    for v in c.values():
        p = v / n
        s -= p * math.log2(p)
    return s


def _kl(pf, pa, alpha=0.5):
    """KL(P_file ‖ P_all)，带 Laplace 平滑避免 log(0)。"""
    keys = set(pf) | set(pa)
    k = len(keys) or 1
    s = 0.0
    for key in keys:
        a = pf.get(key, 0)
        b = pa.get(key, 0)
        # 平滑：加 alpha 个虚拟样本，分母也加
        na = sum(pf.values()) + alpha * k
        nb = sum(pa.values()) + alpha * k
        pa_ = (a + alpha) / na
        pb_ = (b + alpha) / nb
        s += pa_ * math.log2(pa_ / pb_)
    return s


def load_file(path, key="obs34"):
    """返回 (动作列表, (dist桶, 动作) 对列表)。只保留攻击动作且状态完整。"""
    acts = []
    pairs = []
    for line in open(path, encoding="utf-8", errors="ignore"):
        line = line.strip()
        if not line:
            continue
        try:
            r = json.loads(line)
        except Exception:
            continue
        act = r.get("action")
        if not isinstance(act, int) or not (9 <= act <= 21):
            continue
        if r.get(key) is None:
            continue
        nm = r.get("aname")
        if not nm:
            continue
        acts.append(nm)
        d = (r.get("loc") or {}).get("dist")
        if d is not None:
            pairs.append((round(d * 2) / 2, nm))
    return acts, pairs


def mi_of(pairs):
    if not pairs:
        return 0.0, 0.0, 0.0
    A = [a for _, a in pairs]
    D = [d for d, _ in pairs]
    h_a = _H(A)
    h_ad = _H(list(zip(D, A))) - _H(D)
    return h_a, h_ad, h_a - h_ad


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="teach-*.jsonl")
    ap.add_argument("--key", default="obs34",
                    help="用哪个观测字段判「状态完整」（obs / obs34 / obs35）")
    ap.add_argument("--json", default="")
    ap.add_argument("--top", type=int, default=30)
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(CAP, a.glob)))
    if not files:
        print("[mi] 没有匹配文件: %s" % a.glob)
        return 1

    per = {}
    total_acts = collections.Counter()
    total_pairs = []
    for f in files:
        acts, pairs = load_file(f, a.key)
        if not acts:
            continue
        per[os.path.basename(f)] = {
            "acts": acts,
            "pairs": pairs,
            "n": len(pairs) if pairs else len(acts),
        }
        total_acts.update(acts)
        total_pairs.extend(pairs)

    if not per:
        print("[mi] 所有文件都没有可用攻击样本")
        return 1

    n_all = sum(v["n"] for v in per.values())
    h_a, h_ad, mi_all = mi_of(total_pairs)

    print("\n[mi] %d 文件 / %d 攻击样本（%s 完整）" % (len(per), n_all, a.key))
    print("[mi] 合并 MI = %.3f  （H(a)=%.3f  H(a|dist)=%.3f）"
          % (mi_all, h_a, h_ad))
    print("[mi] MI 仅供参考（随样本量单调下降，不可跨批比较）")
    print("[mi] 偏斜告警 KL > %.1f 且占比 > %.0f%%\n"
          % (KL_GATE, 100 * KL_WEIGHT_GATE))

    rows = []
    for name, v in per.items():
        pf = collections.Counter(v["acts"])
        kl = _kl(dict(pf), dict(total_acts))
        _ha, _had, mi = mi_of(v["pairs"])
        w = v["n"] / max(1, n_all)
        # 分类
        flags = []
        if kl > KL_GATE and w > KL_WEIGHT_GATE:
            flags.append("偏斜")
        if v["n"] < MIN_N:
            flags.append("样本少")
        rows.append({
            "file": name, "n": v["n"], "w": w, "mi": mi, "kl": kl,
            "flags": flags,
            "top": ", ".join("%s×%d" % (k, c)
                             for k, c in pf.most_common(4)),
        })

    rows.sort(key=lambda r: (-len(r["flags"]), r["kl"]))

    print("%-46s %6s %6s %6s %6s  %s" %
          ("文件", "n", "占比", "MI", "KL", "标记"))
    print("-" * 108)
    shown = 0
    for r in rows:
        if shown >= a.top:
            break
        if not r["flags"] and shown > 8:
            # 无标记的行只列前 8 个（按 KL 降序，前面的最有信息量）
            continue
        print("%-46s %6d %5.1f%% %6.3f %6.2f  %s"
              % (r["file"][:46], r["n"], 100 * r["w"], r["mi"], r["kl"],
                 "/".join(r["flags"]) or ""))
        shown += 1

    bad = [r for r in rows if "脏" in r["flags"]]
    skew = [r for r in rows if "偏斜" in r["flags"]]

    print("\n[mi] 汇总")
    print("  偏斜批次（KL>%.1f 且占比>%.0f%%，建议降采样）: %d 个"
          % (KL_GATE, 100 * KL_WEIGHT_GATE, len(skew)))
    for r in skew:
        print("    %s  KL=%.2f  占比 %.1f%%  %s"
              % (r["file"], r["kl"], 100 * r["w"], r["top"]))
    print("  ★ 数据取舍请用 train/ab_multi.py 做多种子受控 A/B（见 docs/DATA_PROTOCOL.md）")

    if a.json:
        out = {
            "key": a.key,
            "n_total": n_all,
            "mi_all": mi_all,
            "h_a": h_a,
            "h_a_given_dist": h_ad,
            "mi_gate": MI_GATE,
            "kl_gate": KL_GATE,
            "kl_weight_gate": KL_WEIGHT_GATE,
            "files": rows,
            "skewed": [r["file"] for r in skew],
            "note": "mi 仅供描述，不用于取舍；见 docs/DATA_PROTOCOL.md",
        }
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(out, f, ensure_ascii=False, indent=2)
        print("\n[mi] 写出 %s" % os.path.abspath(a.json))

    return 0


if __name__ == "__main__":
    sys.exit(main())
