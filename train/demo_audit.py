"""demo_audit.py —— 示范数据体检：把「位置字段是死的」那些文件找出来

背景
----
`train/data/demos/*.npz` 里的 `numeric` 列来自 `nrt_obs.numeric32`（32 维）。
其中 `[9..13]` = self_x, self_y, opp_x, opp_y, dist，历史上取的是截图管线 +
已死的 `pos_mem`。于是在坐标地址失效时采集出来的数据是这样的：

    file            n     hp_ok  pos_nonzero  dist_mean
    human01.npz  4869      0.99       4869       0.00    ← 坐标有值但 dist 全 0
    hunt01.npz    541      1.00        541       0.00    ← 同上

这类样本**不能直接拿去训练**：模型会学到「距离恒为 0 = 一直在贴身」，
和真实对局完全不符。本脚本把它们标出来，并给出「哪些文件可用」。

判定（三条，全部要看）
----------------------
1. `dist` 列：全 0 或方差为 0 → dist 死的。
2. `self_x/opp_x` 列：方差为 0 → 坐标死的。
3. 自洽性：`|opp - self|` 与 `dist` 的相关系数。正常应 > 0.6；
   < 0.2 说明 dist 与坐标不同源（拼接错了）。

用法
----
    py demo_audit.py                 # 体检 data/demos/*.npz
    py demo_audit.py --json out.json # 同时写机读结果
    py demo_audit.py --min-ok 0.9    # 收紧判定阈值
"""
import argparse
import glob
import json
import os
import sys

import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEMO_DIR = os.path.join(ROOT, "train", "data", "demos")

# numeric32 布局里的位置列
C_SELF_X, C_SELF_Y, C_OPP_X, C_OPP_Y, C_DIST = 9, 10, 11, 12, 13


def audit_file(path):
    d = np.load(path, allow_pickle=True)
    nu = d["numeric"]
    n = int(nu.shape[0])
    r = {"file": os.path.basename(path), "n": n}

    hp = nu[:, 0]
    r["hp_ok"] = float(np.mean((hp >= 0) & (hp <= 1.0))) if n else 0.0

    dist = nu[:, C_DIST]
    sx, ox = nu[:, C_SELF_X], nu[:, C_OPP_X]
    sy, oy = nu[:, C_SELF_Y], nu[:, C_OPP_Y]

    r["dist_mean"] = float(np.mean(dist)) if n else 0.0
    r["dist_std"] = float(np.std(dist)) if n else 0.0
    r["dist_dead"] = bool(n and r["dist_std"] < 1e-6)
    r["x_std"] = float(np.std(sx)) if n else 0.0
    r["pos_dead"] = bool(n and (np.std(sx) < 1e-6 and np.std(ox) < 1e-6))

    # 自洽性：|opp-self| 与 dist 的相关
    if n > 1:
        gap = np.sqrt((ox - sx) ** 2 + (oy - sy) ** 2)
        if np.std(gap) < 1e-9 or np.std(dist) < 1e-9:
            r["corr"] = None
        else:
            r["corr"] = float(np.corrcoef(gap, dist)[0, 1])
    else:
        r["corr"] = None

    r["usable"] = bool(n >= 30 and r["hp_ok"] >= 0.9
                       and not r["dist_dead"] and not r["pos_dead"]
                       and (r["corr"] is None or r["corr"] >= 0.2))

    # 一句话原因
    if r["usable"]:
        r["why"] = "ok"
    elif n < 30:
        r["why"] = "样本太少"
    elif r["hp_ok"] < 0.9:
        r["why"] = "血量列异常"
    elif r["pos_dead"]:
        r["why"] = "坐标列方差为 0（pos 源失效）"
    elif r["dist_dead"]:
        r["why"] = "dist 列方差为 0（pos 源失效）"
    elif r["corr"] is not None and r["corr"] < 0.2:
        r["why"] = "dist 与坐标不同源（corr=%.2f）" % r["corr"]
    else:
        r["why"] = "未知"
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dir", default=DEMO_DIR)
    ap.add_argument("--json", default="")
    ap.add_argument("--min-ok", type=float, default=0.0,
                    help="只列出 corr >= 该值的文件（默认全列）")
    a = ap.parse_args()

    files = sorted(glob.glob(os.path.join(a.dir, "*.npz")))
    if not files:
        print("[audit] %s 下没有 npz" % a.dir)
        return

    rows = [audit_file(p) for p in files]
    print("%-16s %6s %6s %9s %8s %7s %6s  %s"
          % ("file", "n", "hp_ok", "dist_mean", "dist_std", "corr", "usable", "why"))
    print("-" * 96)
    for r in rows:
        corr = "-" if r["corr"] is None else "%.2f" % r["corr"]
        print("%-16s %6d %6.2f %9.3f %8.4f %7s %6s  %s"
              % (r["file"], r["n"], r["hp_ok"], r["dist_mean"],
                 r["dist_std"], corr, "YES" if r["usable"] else "NO", r["why"]))

    use = [r for r in rows if r["usable"]]
    tot = sum(r["n"] for r in use)
    print("-" * 96)
    print("可用文件 %d/%d，可用帧 %d / 总 %d (%.0f%%)"
          % (len(use), len(rows), tot, sum(r["n"] for r in rows),
             100.0 * tot / max(1, sum(r["n"] for r in rows))))
    if not use:
        print("\n★ 结论：现有示范数据的位置/距离列全是死的，不能用来训练位置相关策略。")
        print("  修法：先 py fixpanel.py --pos 把坐标地址修好，再重新采集。")
        print("  采集时每帧调 obs_contract.check(obs24)，坏帧直接丢，不要落盘。")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "usable_frames": tot}, f,
                      ensure_ascii=False, indent=1)
        print("写入 %s" % a.json)


if __name__ == "__main__":
    main()
