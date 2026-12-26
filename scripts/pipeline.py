# -*- coding: utf-8 -*-
"""pipeline.py —— 一轮训练实验的唯一入口。

目的：把「建集 → 固定验证集 → 多 seed 训练 → 判决」四步压成一条命令，
     让每一轮新数据只需要跑一次、只产出一份短报告，不产生对话里的中间输出。

关键约束（都是踩过的坑，别改）：
  1. 验证集按文件留出，且留出后冻结进 data/val_split.json。
     以后所有批次共用这份 val —— 新采的数据只能进 train。
     换 val = 换考卷，前后数字不可比（本仓库历史上因为 seed 同时改切分
     和初始化，量出过 0.44~0.80 的假噪声）。
  2. 留出按批次时代分层（文件名排序后每 N 个留 1 个）。
     只从最早那批里取 val 会得出「加数据有害」的相反结论。
  3. 判决阈值 = max(2*seed_sd/√n, 2*bootstrap_paired_SE)；配对 bootstrap 需要基线
     的逐样本预测（reports/preds_<tag>.npz）且 val 指纹一致，否则只标「不可比」。
  4. 2026-12-14 起：不再用 val 早停选点（P0-1 泄漏）；固定 epoch 训完，只在最后评一次 val。

用法：
    py scripts/pipeline.py --tag 1208a --files .tmp/_f1208a.txt
    py scripts/pipeline.py --tag base --npz data/bc_all_g_obs34.npz --set-baseline
"""
import argparse, json, os, subprocess, sys, time
import numpy as np

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
VAL_JSON = os.path.join(ROOT, "data", "val_split.json")
REPORTS = os.path.join(ROOT, "reports")
BASE_JSON = os.path.join(REPORTS, "baseline.json")


def build(npz_out, files=None, glob=None, extra=()):
    cmd = [sys.executable, os.path.join(ROOT, "train", "build_bc_atk.py"),
           "--use-obs34", "--out", npz_out]
    if files:
        cmd += ["--files", files]
    elif glob:
        cmd += ["--glob", glob]
    cmd += list(extra)
    r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, encoding="utf-8",
                       errors="replace")
    if r.returncode != 0:
        raise SystemExit("[pipeline] 建集失败:\n" + (r.stdout or "")[-2000:] + (r.stderr or "")[-2000:])
    keep = [ln for ln in r.stdout.splitlines() if "样本" in ln or "分组" in ln or "动作分布" in ln]
    return "\n".join(keep)


def load_pool(npz):
    z = np.load(npz, allow_pickle=True)
    S = z["states"].astype(np.float32)
    A = z["actions"].astype(np.int64)
    G = np.asarray(z["groups"])
    U = np.asarray(z["usable"]).astype(bool) if "usable" in z else np.ones(len(A), bool)
    return S[U], A[U], G[U]


def file_of(g):
    return str(g).split("#")[0]


def val_files_for(all_files, stride=5):
    """批次时代分层：文件名排序后每 stride 个留 1 个。

    排序后同一批次的文件必然相邻，所以这条规则天然在「每个采集日都留一点」，
    不会把 val 全部押在最早那批上。
    """
    uf = sorted(set(all_files))
    return set(f for i, f in enumerate(uf) if i % stride == 0)


def human_prior_weights(n_cls):
    """按真人动作先验给类别权重：w[c] ∝ (人类占比/机器占比)^alpha 归一化。

    机器集 100% 是动作帧、且 skill3 占 20.5%（真人只 3.2%）、c3c2 占 4.9%（真人 0%），
    不校正的话 BC 输出的动作分布离人类差 TVD=0.46。见 train/human_likeness.py --npz。
    """
    import json as _j
    import torch
    pr = _j.load(open(os.path.join(ROOT, "models", "rec_prior.json"), encoding="utf-8"))
    marg = pr["q2_marginal"]
    nm = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
          13: "sub", 14: "extra", 15: "summon", 16: "scroll",
          17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
          22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}
    tot = float(sum(marg.values()))
    w = np.zeros(n_cls, dtype=np.float32)
    for c in range(n_cls):
        w[c] = (marg.get(nm.get(c, ""), 0.0) / tot) if c in nm else 0.0
    # 走位/still 在机器集里没有，给一个中性值避免 0 权重
    w[w <= 0] = 0.02
    w = w / w.sum() * n_cls
    return torch.from_numpy(w.astype(np.float32))


def human_prior_dist(n_cls):
    """真人动作边缘分布（归一化到 1），用来算 TVD。"""
    import json as _j
    pr = _j.load(open(os.path.join(ROOT, "models", "rec_prior.json"), encoding="utf-8"))
    marg = pr["q2_marginal"]
    nm = {9: "attack", 10: "skill1", 11: "skill2", 12: "skill3",
          13: "sub", 14: "extra", 15: "summon", 16: "scroll",
          17: "c1a", 18: "c1c2", 19: "c2a", 20: "c3c2", 21: "c3a",
          22: "ult_a", 23: "ult_b", 24: "ult_c", 25: "c1La", 26: "c3La"}
    tot = float(sum(marg.values())) or 1.0
    d = np.zeros(n_cls, dtype=np.float64)
    for c in range(n_cls):
        d[c] = (marg.get(nm.get(c, ""), 0.0) / tot) if c in nm else 0.0
    return d


def tvd(p, q):
    """两个离散分布的 total variation distance（0=同分布，1=完全不相交）。"""
    return float(0.5 * np.abs(np.asarray(p, dtype=np.float64) - np.asarray(q, dtype=np.float64)).sum())


def train_eval(S, A, tr, va, seeds, epochs, hidden=128, cw=None, ret_dist=False,
               ret_preds=False):
    """固定 epoch 训练（不在 val 上选点，P0-1），最后只在 val 评一次。

    返回: ret_preds & ret_dist -> (res, dists, preds)；仅 ret_dist -> (res, dists)；
    否则 res。preds 形状 (n_seeds, len(va))，是各 seed 最终模型的 argmax。
    """
    import torch, torch.nn.functional as F
    _tp = os.path.join(ROOT, "train")
    if _tp not in sys.path:
        sys.path.insert(0, _tp)
    from train_ppo import PolicyNet
    in_dim = S.shape[1]
    n_cls = int(max(int(A.max()) + 1, 27))
    St, At = torch.from_numpy(S), torch.from_numpy(A)
    out = []
    dists = []
    preds = []
    y_va_t = At[va]
    for sd in seeds:
        torch.manual_seed(sd)
        np.random.seed(sd)
        rng = np.random.RandomState(1000 + sd)   # 采样与初始化解耦
        net = PolicyNet(state_dim=in_dim, num_actions=n_cls, hidden=hidden)
        opt = torch.optim.AdamW(net.parameters(), lr=1e-3, weight_decay=1e-4)
        sch = torch.optim.lr_scheduler.CosineAnnealingLR(opt, T_max=epochs)
        for ep in range(epochs):
            net.train()
            perm = rng.permutation(tr)
            for s0 in range(0, len(perm), 64):
                b = perm[s0:s0 + 64]
                if len(b) < 2:
                    continue
                lo, _ = net(St[b])
                loss = F.cross_entropy(lo, At[b], weight=cw)
                opt.zero_grad(); loss.backward()
                torch.nn.utils.clip_grad_norm_(net.parameters(), 5.0)
                opt.step()
            sch.step()
        # 固定 epoch：只在最后一次评估 val（不参与任何模型选择）
        net.eval()
        with torch.no_grad():
            prd_t = net(St[va])[0].argmax(1)
        prd = prd_t.numpy().astype(np.int16)
        rec = [float((prd_t[y_va_t == c] == c).float().mean())
               for c in y_va_t.unique().tolist() if int((y_va_t == c).sum()) > 0]
        cnt = np.bincount(prd, minlength=n_cls).astype(np.float64)
        dists.append(cnt / max(1.0, cnt.sum()))
        out.append(float(np.mean(rec)) if rec else 0.0)
        preds.append(prd)
    if ret_preds and ret_dist:
        return out, dists, np.stack(preds, axis=0)
    if ret_preds:
        return out, np.stack(preds, axis=0)
    if ret_dist:
        return out, dists
    return out


def val_fingerprint(S, A, G, va):
    """val 样本身份指纹：前 23 维 obs + 动作 + groups（顺序敏感）。

    排除 v[23] no_hit_time：它在 obs35 与 obs43 两个 npz 里差 0.0009（探针已知
    写死/口径不同），不能当样本身份。其余 0..22 列完全一致。
    """
    import hashlib
    h = hashlib.sha1()
    n0 = min(23, S.shape[1])
    h.update(np.ascontiguousarray(S[va][:, :n0], dtype=np.float32).round(5).tobytes())
    h.update(np.ascontiguousarray(A[va], dtype=np.int64).tobytes())
    h.update(("\n".join(str(x) for x in G[va])).encode("utf-8"))
    return h.hexdigest()[:16]


def paired_bootstrap(preds_a, preds_b, y, n_boot=5000, seed=20261214):
    """同一 val 样本逐样本配对、类内分层的 bootstrap（preds_* 形状 seeds×N）。

    返回 (obs_delta, se, lo95, hi95)。obs_delta = balacc(b) - balacc(a)。
    按 true class 分层重采样，保持每类样本数，避免小类被抽空。
    """
    y = np.asarray(y, dtype=np.int64)
    ca = (np.asarray(preds_a) == y[None, :]).mean(axis=0)
    cb = (np.asarray(preds_b) == y[None, :]).mean(axis=0)
    diff = cb - ca
    cls = np.unique(y)
    obs = float(np.mean([diff[y == c].mean() for c in cls]))
    rng = np.random.RandomState(seed)
    boot = np.zeros(n_boot, dtype=np.float64)
    for c in cls:
        d = diff[y == c]
        n_c = len(d)
        W = rng.multinomial(n_c, np.full(n_c, 1.0 / n_c), size=n_boot)
        boot += (W @ d) / n_c
    boot /= max(1, len(cls))
    se = float(boot.std(ddof=1))
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return obs, se, float(lo), float(hi)


def record_val_use(vfp, val_json, tag):
    """P0-3：记录同一份冻结 val 被查看（跑过 pipeline）的次数。

    次数本身不改判据，只把「这个 val 已经被多少轮实验看过」写进报告，
    提醒候选胜出后必须在新采集的未看过批次复验。写失败不影响训练主流程。
    """
    path = os.path.join(REPORTS, "val_usage.json")
    now = time.strftime("%Y-%m-%d %H:%M:%S")
    try:
        if os.path.exists(path):
            led = json.load(open(path, encoding="utf-8"))
        else:
            led = {"version": 1, "by_fingerprint": {}}
        bf = led.setdefault("by_fingerprint", {})
        e = bf.setdefault(vfp, {"val_json": os.path.relpath(val_json, ROOT).replace("\\", "/"),
                                "runs": 0, "tags": [], "first": now, "last": now})
        e["runs"] = int(e.get("runs", 0)) + 1
        e["last"] = now
        tags = e.setdefault("tags", [])
        tags.append(tag)
        if len(tags) > 200:
            e["tags"] = tags[-200:]
        json.dump(led, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        return e["runs"]
    except Exception:
        return None


def default_manifest():
    """默认清单：优先复用 .tmp/_all380.txt，否则扫 .cap 下所有非空 jsonl。

    build_bc_atk.py --files 只认 .cap/ 下的**纯文件名**，且不能有 0 字节文件，
    所以这里只写 basename，并过滤 Length==0（0 字节会让 build 直接 return 3）。
    """
    cached = os.path.join(ROOT, ".tmp", "_all380.txt")
    if os.path.exists(cached):
        return cached
    cap = os.path.join(ROOT, ".cap")
    names = []
    for fn in os.listdir(cap):
        if not fn.endswith(".jsonl"):
            continue
        try:
            if os.path.getsize(os.path.join(cap, fn)) == 0:
                continue
        except OSError:
            continue
        names.append(fn)
    names.sort()
    out = os.path.join(ROOT, ".tmp", "_auto.txt")
    os.makedirs(os.path.dirname(out), exist_ok=True)
    with open(out, "w", encoding="ascii", newline="\n") as f:
        f.write("\n".join(names) + "\n")
    print("[pipeline] 自动清单 %d 个文件 → %s" % (len(names), out))
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tag", required=True)
    ap.add_argument("--files", help="显式文件名清单（每行一个纯文件名，无 BOM）")
    ap.add_argument("--glob", help="不传 --files 时用")
    ap.add_argument("--npz", help="跳过建集，直接用现成 npz")
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--epochs", type=int, default=60)
    ap.add_argument("--set-baseline", action="store_true")
    ap.add_argument("--val-stride", type=int, default=5)
    ap.add_argument("--build-extra", default="",
                    help="透传给 build_bc_atk 的额外开关（空格分隔），如 --keep-move")
    ap.add_argument("--cw", choices=["none", "prior"], default="none",
                    help="prior=按真人动作先验给类别权重（需要 models/rec_prior.json）")
    ap.add_argument("--val-json", default=None,
                    help="换一份验证集划分（默认 data/val_split.json）。"
                         "评「人类数据能不能学会」时必须换，否则 val 全是旧语料文件，"
                         "量的是『人类数据对旧数据的迁移』而不是『人类行为可学性』")
    a = ap.parse_args()
    os.makedirs(REPORTS, exist_ok=True)

    # 不给 --files/--glob/--npz 时自动用全语料清单，避免 build 捞不到样本。
    if not a.npz and not a.files and not a.glob:
        a.files = default_manifest()

    npz = a.npz or os.path.join(ROOT, "data", "_p_%s.npz" % a.tag)
    extra = [x for x in (a.build_extra or "").split(" ") if x]
    build_log = "(复用现成 npz)" if a.npz else build(npz, a.files, a.glob, tuple(extra))
    S, A, G = load_pool(npz)
    files = [file_of(g) for g in G]

    val_json = a.val_json or VAL_JSON
    if os.path.exists(val_json):
        vf = set(json.load(open(val_json, encoding="utf-8"))["val_files"])
        frozen = True
    else:
        vf = val_files_for(files, a.val_stride)
        os.makedirs(os.path.dirname(val_json) or ".", exist_ok=True)
        json.dump({"val_files": sorted(vf), "stride": a.val_stride, "rule": "sorted-by-name-every-Nth"},
                  open(val_json, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        frozen = False

    va = np.array([i for i, f in enumerate(files) if f in vf])
    tr = np.array([i for i, f in enumerate(files) if f not in vf])
    if len(va) < 50 or len(tr) < 100:
        raise SystemExit("[pipeline] val/train 太小（va=%d tr=%d），检查清单" % (len(va), len(tr)))

    seeds = list(range(a.seeds))
    cw = None
    if a.cw == "prior":
        n_cls = int(max(int(A.max()) + 1, 27))
        cw = human_prior_weights(n_cls)
        print("[pipeline] 真人先验类权重：" + " ".join("%.2f" % x for x in cw.tolist()))
    n_cls_all = int(max(int(A.max()) + 1, 27))
    res, dists, preds = train_eval(S, A, tr, va, seeds, a.epochs, cw=cw,
                                   ret_dist=True, ret_preds=True)
    vfp = val_fingerprint(S, A, G, va)
    val_runs = record_val_use(vfp, val_json, a.tag)
    pred_file = "preds_%s.npz" % a.tag
    np.savez_compressed(os.path.join(REPORTS, pred_file),
                        preds=preds.astype(np.int16),
                        labels=A[va].astype(np.int16),
                        groups=np.array([str(g) for g in G[va]], dtype="U160"),
                        val_fingerprint=np.array(vfp))
    m = float(np.mean(res)); sd = float(np.std(res, ddof=1)) if len(res) > 1 else 0.0
    # 与真人动作分布的 TVD（balacc 奖励像机器，TVD 才是「像人」的判据）
    hd = human_prior_dist(n_cls_all)
    mean_dist = np.mean(np.stack(dists), axis=0)
    tvd_model = tvd(mean_dist, hd)
    lab_cnt = np.bincount(A[va].astype(int), minlength=n_cls_all).astype(np.float64)
    tvd_data = tvd(lab_cnt / max(1.0, lab_cnt.sum()), hd)
    seed_two_sigma = 2.0 * sd / max(1.0, np.sqrt(len(res)))

    uniq_obs = len(set(map(tuple, np.round(S, 4).tolist())))
    stat = {
        "tag": a.tag, "npz": os.path.basename(npz), "rows": int(len(A)),
        "train": int(len(tr)), "val": int(len(va)),
        "val_files": len(vf), "files": len(set(files)),
        "classes": len(set(A.tolist())), "in_dim": int(S.shape[1]),
        "dup_pct": round(100.0 * (1 - uniq_obs / len(S)), 1),
        "balacc": round(m, 4), "sd": round(sd, 4),
        "two_sigma_seed": round(seed_two_sigma, 4), "two_sigma": round(seed_two_sigma, 4),
        "per_seed": [round(x, 3) for x in res],
        "tvd_model": round(tvd_model, 4), "tvd_data": round(tvd_data, 4),
        "val_fingerprint": vfp,
        "val_json": os.path.relpath(val_json, ROOT).replace("\\", "/"),
        "preds_file": pred_file, "fixed_epochs": int(a.epochs),
        "val_seen_runs": val_runs,
    }

    L = ["# VERDICT %s" % a.tag, "",
         "| 项 | 值 |", "|---|---|",
         "| 样本 / 训练 / 验证 | %d / %d / %d |" % (stat["rows"], stat["train"], stat["val"]),
         "| 文件数 / val 文件数 | %d / %d |" % (stat["files"], stat["val_files"]),
         "| 类别 / 输入维度 | %d / %d |" % (stat["classes"], stat["in_dim"]),
         "| 重复观测率 | %.1f%% |" % stat["dup_pct"],
         "| 平衡准确率 | **%.4f ± %.4f**（%d seed） |" % (m, sd, len(seeds)),
         "| seed 2σ / 配对阈值 | %.4f / 待算 |" % seed_two_sigma,
         "| 逐 seed | %s |" % ", ".join("%.3f" % x for x in res),
         "| 与真人动作分布 TVD | **%.4f**（数据天花板 %.4f） |" % (tvd_model, tvd_data),
         "| 验证集 | %s（%s） |" % (os.path.basename(val_json), "冻结" if frozen else "本次生成并冻结"),
         "| val 指纹 | %s |" % vfp,
         "| val 已查看轮数（含本轮） | %s |" % (val_runs if val_runs is not None else "unknown"),
         ""]
    if isinstance(val_runs, int) and val_runs > 50:
        L += ["", "> P0-3 提醒：同一份冻结 val 已复用 %d 轮；任何「显著」结论都应在未看过的新采批次上复验。" % val_runs]

    two_sigma_used = seed_two_sigma
    paired_row = None
    if os.path.exists(BASE_JSON) and not a.set_baseline:
        b = json.load(open(BASE_JSON, encoding="utf-8"))
        d = m - b["balacc"]
        paired = None
        bp = b.get("preds_file")
        if b.get("val_fingerprint") == vfp and bp:
            bpath = bp if os.path.isabs(bp) else os.path.join(REPORTS, bp)
            if os.path.exists(bpath):
                pb = np.load(bpath, allow_pickle=False)
                if (pb["preds"].shape[1] == len(va)
                        and str(pb["val_fingerprint"]) == vfp
                        and np.array_equal(pb["labels"], A[va].astype(np.int16))):
                    obs, se, lo, hi = paired_bootstrap(pb["preds"], preds, A[va])
                    paired = {"obs": round(obs, 4), "se": round(se, 4),
                              "lo95": round(lo, 4), "hi95": round(hi, 4)}
                    stat["paired_bootstrap"] = paired
                    stat["paired_se"] = round(se, 4)
                    two_sigma_used = max(seed_two_sigma, 2.0 * se)
        stat["two_sigma"] = round(two_sigma_used, 4)
        if paired:
            paired_row = "配对 bootstrap SE = %.4f（Δ_obs=%+.4f，95%% CI [%+.4f, %+.4f]）" % (
                paired["se"], paired["obs"], paired["lo95"], paired["hi95"])
            verdict = "**显著**" if abs(d) > two_sigma_used else "噪声内（不要下结论）"
        else:
            verdict = "不可比（基线缺配对预测或 val 指纹不同）"
        L += ["## 与基线对比（同一份冻结 val）", "",
              "- 基线 " + b["tag"] + "：%.4f" % b["balacc"],
              "- 本轮 " + a.tag + "：%.4f" % m,
              "- Δ = **%+.4f**，阈值 = **%.4f**（max(seed 2σ=%.4f, 配对 2SE)）→ %s"
              % (d, two_sigma_used, seed_two_sigma, verdict)]
        if paired_row:
            L += ["- " + paired_row]
        L += ["", ""]
        stat["delta_vs_base"] = round(d, 4)
        stat["verdict"] = verdict
        stat["threshold_used"] = round(two_sigma_used, 4)

    L = [x.replace("| seed 2σ / 配对阈值 | %.4f / 待算 |" % seed_two_sigma,
                   "| seed 2σ / 最终阈值 | %.4f / %.4f |" % (seed_two_sigma, two_sigma_used))
         for x in L]

    if a.set_baseline:
        json.dump(stat, open(BASE_JSON, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        L += ["## 已设为基线", "", "后续所有轮次的 Δ 都会对着这一行算。", ""]

    L += ["## 建集输出", "", "```", build_log.strip(), "```", ""]
    out_md = os.path.join(REPORTS, "VERDICT_%s.md" % a.tag)
    open(out_md, "w", encoding="utf-8").write("\n".join(L))
    json.dump(stat, open(os.path.join(REPORTS, "VERDICT_%s.json" % a.tag), "w",
                         encoding="utf-8"), ensure_ascii=False, indent=1)
    print("\n".join(L))
    print("[pipeline] → %s" % out_md)


if __name__ == "__main__":
    main()
