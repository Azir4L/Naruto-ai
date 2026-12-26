# -*- coding: utf-8 -*-
"""隐藏状态审计：obs34 里到底是什么没被写进去。

## 背景（2026-11-07 实测）

- 同一切分（按文件留出）下：模型平衡 acc 0.564 / kNN(k=1) 0.542 → **几乎重合**
- kNN(k=1) 的 top1 是 0.698 → 即「最近邻在 obs34 空间里，标签只有 70% 一致」

这两个数字合起来说明：**obs34 已经把能拿的信息拿完了，剩下 30% 的不一致
来自 obs 里根本没有的量**（采集器内部状态）。模型再大也学不到。

## 做法

对若干「候选隐藏变量」，把原始特征 + 候选拼起来，重算 kNN(k=1) 的标签一致率。
一致率上升 = 这个候选确实是隐藏状态。

候选项（来自 `runtime/autoplay.py` 的 `act_once()` 分支）：
- `want`      距离课程当前目标档（`_band_i` 的产物）
- `band`      `want` 的序号（同上，换个编码）
- `lag`       上一拍到现在隔了几拍
- `starve`   「连续没命中」计数 —— 已在 obs24 的 v[23]，但看它是否真被用上
- `ep`        局号（批次上下文的上界测试）

## 判读（★ 必须排除「事后结果」）

- 某候选把一致率抬高 >0.03 **且它是决策时刻可获得的** → 真隐藏状态，应写进 obs
- 抬高但只在动作结算后才写入 → **标签泄漏**（它编码了 hit，而 hit 与 action 相关）
- 都不抬 → 隐藏状态在别处（`_atk_hold` / `_bad` / `_sub_hold` 这些没落盘的量），
  只能靠「让采集器变成纯状态函数」来消灭，不能靠加维度

**已实测的泄漏案例（勿重走）**：日志里的 `lag`（`_attr_lag`，见
`runtime/autoplay.py:1836`）是 `_flush()` 时写的**归因延迟**。取值分布：

```
lag=None  12,152 条   → hit=False 12,124（命中根本没结算）
lag=2..13 9,000+ 条   → hit=True  dmg=True（全部命中）
```

`obs34 + lag` 让 kNN 一致率 +0.0565，看似「真隐藏状态」，**实际是泄漏**：
它在决策时还不存在。判断一个候选是否合法，必须回到代码看它**在哪个时刻被写**。

```bash
py train/hidden_audit.py --npz data/bc_all_g_obs34.npz
```
"""
import argparse
import json
import os
import sys

import numpy as np

CAP = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".cap")


def knn_agree(X, y, files, uniq, seed=0, k=1):
    """按文件留出，算 kNN(k=1) 的标签一致率（等价于「最近邻标签 == 自己标签」的比例）。

    `files` 是**逐样本**的文件名数组，`uniq` 是去重后的文件名列表。
    """
    rng = np.random.RandomState(seed)
    n_va = max(1, int(round(len(uniq) * 0.34)))
    va = set(uniq[i] for i in rng.permutation(len(uniq))[:n_va])
    m_va = np.isin(files, list(va))
    Xtr, ytr = X[~m_va], y[~m_va]
    Xva, yva = X[m_va], y[m_va]
    mu = Xtr.mean(0)
    sd = Xtr.std(0) + 1e-6
    A = (Xtr - mu) / sd
    B = (Xva - mu) / sd
    d = (B * B).sum(1)[:, None] - 2.0 * (B @ A.T) + (A * A).sum(1)[None, :]
    nn = np.argmin(d, axis=1)
    pred = ytr[nn]
    return float((pred == yva).mean()), len(yva)


def load_rows(glob_pat, want_files=None):
    """从 .cap JSONL 里按 (文件名, 行序) 抽取候选字段，与 npz 的 groups 对齐。"""
    import glob as _g
    rows = {}
    todo = want_files if want_files is not None else None
    for p in sorted(_g.glob(glob_pat)):
        base = os.path.basename(p)
        if base.endswith("-reattr.jsonl"):
            continue
        if todo is not None and base not in todo:
            continue
        out = []
        prev_atk = 8.0            # 上一个非移动动作的编号（8 = still，即没有前摇锁定）
        for line in open(p, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            an = r.get("aname") or ""
            if an.startswith("move_") or an == "still":
                continue
            out.append({
                "want": float(r.get("want") or 0.0),
                "starve": float(r.get("starve") or 0.0),
                "lag": float(r.get("lag") or 0.0),
                "ep": float(r.get("ep") or 0.0),
                # ★ 上一拍出的是什么招 → 决定 `_atk_hold` 还剩多少拍硬直。
                #   这是**决策时刻已知**的合法量（过去发生的事），不是泄漏。
                "prev": prev_atk,
            })
            prev_atk = float(ACTION_INDEX.get(an, 8))
        rows[base] = out
    return rows


# 22 维动作空间的固定编号（`runtime/nrt_actions.py`），用于把「上一拍动作」数值化
ACTION_INDEX = {
    "attack": 9, "skill1": 10, "skill2": 11, "skill3": 12, "sub": 13,
    "extra": 14, "summon": 15, "scroll": 16,
    "c1a": 17, "c1c2": 18, "c2a": 19, "c3c2": 20, "c3a": 21, "still": 8,
}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", required=True)
    ap.add_argument("--glob", default="../.cap/teach-*.jsonl")
    a = ap.parse_args()

    z = np.load(a.npz, allow_pickle=True)
    S = np.asarray(z["states"], dtype=np.float32)
    A = np.asarray(z["actions"]).astype(np.int64)
    G = np.asarray([str(x) for x in z["groups"]])
    files = np.asarray([g.split("#")[0] for g in G])
    uniq = sorted(set(files.tolist()))

    print("[audit] npz %s：%d 样本 / %d 文件 / %d 类" %
          (os.path.basename(a.npz), len(A), len(uniq), len(set(A.tolist()))))

    pat = os.path.join(CAP, os.path.basename(a.glob))
    raw = load_rows(pat, set(uniq))
    missing = [f for f in uniq if f not in raw]
    print("[audit] 日志匹配 %d / %d 文件%s" %
          (len(raw), len(uniq), ("，缺 %d" % len(missing)) if missing else ""))

    # 逐文件按序对齐（build_bc_atk 是按文件顺序 + 行顺序 append 的）
    cand = {k: np.full(len(A), np.nan, dtype=np.float32)
            for k in ("want", "starve", "lag", "ep", "prev")}
    pos = 0
    aligned = 0
    for f in uniq:
        n_file = int((files == f).sum())
        lst = raw.get(f, [])
        take = min(n_file, len(lst))
        for k in cand:
            cand[k][pos:pos + take] = [r[k] for r in lst[:take]]
        if take == n_file:
            aligned += 1
        pos += n_file
    print("[audit] 字段对齐：%d / %d 个文件完全对上" % (aligned, len(uniq)))

    # ★ 只在「所有候选都对得上」的子集里比较 —— 否则缺字段的行会被填 0，
    #   最近邻全被拖到那个全零簇，一致率会假性暴跌（首版就是这么错的：
    #   obs34 0.698 → +want 0.428，其实是 8 个文件被清零造成的）。
    ok = np.ones(len(A), dtype=bool)
    for k in cand:
        ok &= np.isfinite(cand[k])
    n_ok = int(ok.sum())
    print("[audit] 可用于对照的子集：%d / %d 样本（全部候选都有值）" % (n_ok, len(A)))
    if n_ok < 500:
        print("[audit] 子集太小，放弃")
        return 2

    S_ok = S[ok]
    A_ok = A[ok]
    files_ok = files[ok]
    uniq_ok = sorted(set(files_ok.tolist()))

    base_agree, n_va = knn_agree(S_ok, A_ok, files_ok, uniq_ok)
    print("\n%-22s kNN(k=1) 标签一致率" % "特征集")
    print("-" * 52)
    print("%-22s %.4f   (val n=%d, %d 文件)" % ("obs34", base_agree, n_va, len(uniq_ok)))

    # ★ 哪些候选是「决策时刻就存在」的合法字段，哪些是事后结算的泄漏。
    #   `lag`  = `_attr_lag`，在 `_flush()` 里写（动作结算之后）→ 泄漏，不是观测。
    #   `ep`   = 局号，批次上下文，与单帧决策无关。
    #   `starve` / `want` / `prev` 在决策前就有值（`act_once()` 读的都是上一拍的），合法。
    #
    #   ★ `prev`（上一拍出的是什么招）不是多余的：它决定了 `_atk_hold` 还剩几拍硬直，
    #     而 `act_once()` 在硬直期间只发 still。所以「同样观测、上一拍是 skill3 vs
    #     上一拍是 attack」会给出不同标签 —— 这正是缺的那个隐藏状态。
    LEAKY = {"lag", "ep"}
    CANDS = ("want", "starve", "lag", "ep", "prev")

    results = {}
    for k in CANDS:
        col = cand[k][ok].reshape(-1, 1)
        agree, _ = knn_agree(np.hstack([S_ok, col]), A_ok, files_ok, uniq_ok)
        results[k] = agree
        d = agree - base_agree
        if k in LEAKY:
            tag = "   ✗ 泄漏（决策时不存在，禁止入 obs）" if d > 0.03 else "   （泄漏项，已被排除）"
        else:
            tag = "   ★ 合法隐藏状态" if d > 0.03 else ""
        print("%-22s %.4f   Δ%+.4f%s" % ("obs34 + " + k, agree, d, tag))

    print("\n[audit] 结论：")
    legal = [k for k, v in results.items()
             if v - base_agree > 0.03 and k not in LEAKY]
    if legal:
        print("  合法候选（决策时刻已知）补上了信息：%s —— 应写进观测契约" % ", ".join(legal))
    else:
        print("  没有「合法且有效」的候选 → 隐藏状态不在日志字段里")
        print("  （`_atk_hold` / `_bad` / `_sub_hold` / `_pending_dir` / `_frozen`")
        print("    这些只在进程内、没落盘）→ 只能靠「让采集器变成纯状态函数」消灭")
    leak = [k for k, v in results.items() if v - base_agree > 0.03 and k in LEAKY]
    if leak:
        print("  ⚠ %s 抬高了一致率，但它们是决策后写入的 → 属标签泄漏，不可采用" % ", ".join(leak))
    return 0


if __name__ == "__main__":
    sys.exit(main())
