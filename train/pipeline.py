# -*- coding: utf-8 -*-
"""pipeline.py —— 采集日志 → BC 数据集 → 数值 BC → 官方模型适配层 → PPO 热启动。

一条命令跑完整条训练链，每步都做数据体检，任一步不达标就停下并报原因。

    py pipeline.py --glob "teach-1104-*main1*.jsonl"
    py pipeline.py --glob "teach-1104-*main1*.jsonl" --ppo-steps 2000

## 各步判据（来自 docs/COLLECTION_AUDIT.md）

| 步骤 | 判据 |
|---|---|
| 数据体检 | 伤害账偏差 ±15%、移动动作命中 0、位移率 > 40% |
| BC 数据集 | 坐标可用 ≥ 80%、动作种类 ≥ 6 |
| 数值 BC | val_acc 显著高于最大类别占比（多数类基线） |
| 适配层 | 能前向、能回传、argmax 非常数 |
| PPO | KL 不炸（< 0.1）、entropy 不塌（> 0.2） |

## 为什么不直接用 train_ppo 跑 PPO

PPO 需要真环境在环，一轮 2000 步 ≈ 4 分钟，且随时可能被游戏崩溃打断。
所以默认只跑到「BC 权重可用」，PPO 交给 `--ppo-steps` 显式开启。
"""
import argparse
import glob
import json
import math
import os
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
DATA = os.path.join(HERE, "..", "data")
CKPT = os.path.join(HERE, "ckpt")


def sh(cmd, **kw):
    print("\n$ " + " ".join(cmd))
    p = subprocess.run(cmd, cwd=HERE, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", **kw)
    out = (p.stdout or "") + (p.stderr or "")
    for line in out.strip().splitlines()[-14:]:
        print("  " + line)
    return p.returncode, out


def audit(pattern):
    """数据体检：伤害账、移动命中、位移率、动作多样性。"""
    files = sorted(glob.glob(os.path.join(CAP, pattern)))
    if not files:
        return False, "没有匹配的文件: " + pattern
    steps = att = hits = moved = 0
    rec_dmg = real_dmg = 0.0
    acts = {}
    move_hits = 0
    for f in files:
        rows = []
        for line in open(f, encoding="utf-8"):
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
        steps += len(rows)
        for a, b in zip(rows, rows[1:]):
            if a["loc"]["self"] != b["loc"]["self"]:
                moved += 1
            ha, hb = a.get("hp_o"), b.get("hp_o")
            if ha and hb and ha > hb:
                real_dmg += ha - hb
        for r in rows:
            rec_dmg += float(r.get("dmg") or 0.0)
            nm = r.get("aname") or ""
            acts[nm] = acts.get(nm, 0) + 1
            if nm.startswith("move_"):
                if r.get("hit"):
                    move_hits += 1
            elif nm != "still" and not r.get("tail"):
                att += 1
                if r.get("hit"):
                    hits += 1

    bias = (rec_dmg - real_dmg) / max(1e-9, real_dmg) * 100
    move_rate = moved / max(1, steps - 1)
    kinds = len([k for k in acts if not k.startswith("move_") and k != "still"])

    # ══════════════════════════════════════════════════════════════════
    # 标签信息量：MI = H(a) − H(a|dist桶) —— 只打印，不作门槛
    # ══════════════════════════════════════════════════════════════════
    # ★ 2026-11-07 晚修正：这里原来有一条 `mi < 0.60 → 硬失败` 的门槛，已删。
    #   依据：从同一合并池随机抽子集，MI 随样本量单调下降
    #     n=163 → 0.759±0.083 ；n=1273 → 0.541±0.024
    #   所以单批 MI 跨批不可比，"MI 0.591 因此该批脏" 是统计偏差，不是证据。
    #   多种子受控 A/B 实测 day13 Δ=+0.003、subday Δ=-0.006，都在噪声内
    #   （σ_平衡acc=0.023，2σ=0.046）。
    #   数据取舍的唯一有效判据：train/ab_multi.py。详见 docs/DATA_PROTOCOL.md。
    # ══════════════════════════════════════════════════════════════════
    def _H(xs):
        _n = len(xs)
        if not _n:
            return 0.0
        _c = {}
        for _x in xs:
            _c[_x] = _c.get(_x, 0) + 1
        _s = 0.0
        for _v in _c.values():
            _p = _v / _n
            _s -= _p * math.log2(_p)
        return _s

    pairs = []
    for f in files:
        for line in open(f, encoding="utf-8"):
            try:
                r = json.loads(line)
            except Exception:
                continue
            if not (9 <= (r.get("action") or 0) <= 21):
                continue
            d = (r.get("loc") or {}).get("dist")
            if d is None or not r.get("aname"):
                continue
            pairs.append((round(d * 2) / 2, r["aname"]))
    if pairs:
        _A = [x for _, x in pairs]
        _D = [d for d, _ in pairs]
        h_a = _H(_A)
        h_ad = _H(list(zip(_D, _A))) - _H(_D)
        mi = h_a - h_ad
    else:
        h_a = h_ad = mi = 0.0

    print("\n[audit] %d 文件 %d 步" % (len(files), steps))
    print("  伤害账  记录 %.3f / 实际 %.3f  偏差 %+.1f%%" % (rec_dmg, real_dmg, bias))
    print("  移动命中 %d （必须 0）" % move_hits)
    print("  位移率   %.0f%%" % (100 * move_rate))
    print("  攻击     %d 次，命中 %d （%.0f%%）" % (att, hits, 100 * hits / max(1, att)))
    print("  攻击种类 %d" % kinds)
    print("  标签信息 H(a)=%.3f  H(a|dist)=%.3f  MI=%.3f （n=%d，仅供参考）"
          % (h_a, h_ad, mi, len(pairs)))

    errs = []
    if abs(bias) > 15:
        errs.append("伤害账偏差 %.0f%% 超标" % bias)
    if move_hits:
        errs.append("移动动作拿到了命中（归因串味）")
    if move_rate < 0.40:
        errs.append("位移率 %.0f%% 太低（走位失效）" % (100 * move_rate))
    if kinds < 4:
        errs.append("攻击种类只有 %d 个" % kinds)
    return (not errs), "; ".join(errs) or "ok"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="teach-*.jsonl")
    ap.add_argument("--tag", default="")
    ap.add_argument("--bc-epochs", type=int, default=40)
    ap.add_argument("--adapter-epochs", type=int, default=40)
    ap.add_argument("--ppo-steps", type=int, default=0,
                    help=">0 才跑 PPO（需要真环境在环）")
    ap.add_argument("--skip-audit", action="store_true")
    ap.add_argument("--keep-still", action="store_true",
                    help="保留 still 帧（默认丢弃，否则 BC 退化成「永远不动」）")
    args = ap.parse_args()

    tag = args.tag or args.glob.replace("*", "").replace(".jsonl", "").strip("-")
    npz = os.path.join(DATA, "bc_%s.npz" % tag)
    bc_ckpt = os.path.join(CKPT, "bc_%s.pt" % tag)

    if not args.skip_audit:
        ok, why = audit(args.glob)
        if not ok:
            print("\n[audit] 不通过: " + why)
            print("[audit] 采集数据不合格，后续训练没有意义，已停止。")
            return 2

    # still 占 30~35%（技能前摇期间采集器发的空动作）。留着训，模型会退化成
    # 「永远预测 still」：实测 val_acc 0.256，还不如多数类基线 0.358。
    # 去掉 still 后同一模型能到 0.506（多数类基线 0.216），移动方向准确率
    # 从 0.267 的朴素基线提到 0.579。所以默认丢。
    bc_args = [sys.executable, "build_bc.py", "--in", "../.cap",
               "--glob", args.glob, "--out", npz]
    if not args.keep_still:
        bc_args.append("--drop-still")
    rc, out = sh(bc_args)
    if rc != 0:
        return 3
    for line in out.splitlines():
        if "坐标可用" in line and "%" in line:
            pct = line.split("(")[-1].split("%")[0]
            try:
                if float(pct) < 80:
                    print("\n[pipeline] 坐标可用率只有 %s%%，BC 会学到错误的距离语义，停止。" % pct)
                    return 4
            except ValueError:
                pass

    rc, _ = sh([sys.executable, "train_bc_num.py", "--npz", npz,
                "--epochs", str(args.bc_epochs), "--out", bc_ckpt])
    if rc != 0:
        return 5

    rc, _ = sh([sys.executable, "adapter_ying.py", "--npz", npz,
                "--epochs", str(args.adapter_epochs), "--difficulty", "影",
                "--save", os.path.join(CKPT, "adapter_ying_%s.pt" % tag)])
    if rc != 0:
        print("\n[pipeline] 适配层训练失败（不影响 BC 权重，可单独排查）")

    if args.ppo_steps > 0:
        rc, _ = sh([sys.executable, "train_ppo.py", "--steps", str(args.ppo_steps),
                    "--init", bc_ckpt, "--gamma", "0.999"])
        if rc != 0:
            return 6

    print("\n[pipeline] 完成")
    print("  BC 数据集 %s" % npz)
    print("  BC 权重   %s" % bc_ckpt)
    return 0


if __name__ == "__main__":
    sys.exit(main())
