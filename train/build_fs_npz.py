"""build_fs_npz.py —— 把 fs_auto.py / fs_cap39.py 的输出建成训练 npz。

两条入口：
  --glob "models/nn/fa_*.jsonl"   带 `obs`(39) + `action` 的采集（fs_auto）
  --glob "models/nn/fsc_*.jsonl"  只有官方字段的采集（fs_cap39，无 action，仅做数据体检）

产出格式与 `build_bc_atk.py` 完全一致（states/actions/rewards/next_states/dones/usable），
所以 `train_bc_num.py` / `eval_bc.py` / `sweep_samples.py` / `train_ppo.py` 直接能用。

奖励由官方血量差反推，不依赖自测内存：
    r = 100 * (hp_o[t] - hp_o[t+1]) - 60 * (hp_s[t] - hp_s[t+1])
（敌方掉血为正、我方掉血为负；系数按「输一局比赢一局更伤」取 0.6 权重）

用法：
    py build_fs_npz.py --glob "../models/nn/fa_*.jsonl" --out ../data/fs39_auto.npz
"""
import sys, os, glob, json, argparse
import numpy as np

FS_DIM = 39


def load(p):
    rows = []
    for line in open(p, encoding="utf-8"):
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError:
            pass
    return rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--only-hit", action="store_true", help="只留命中（敌方掉血）的帧")
    ap.add_argument("--no-move", action="store_true", default=True,
                    help="丢掉移动/静止动作，只留出招（默认开）")
    a = ap.parse_args()

    files = sorted(glob.glob(a.glob))
    if not files:
        print("[fs_npz] 没有匹配的文件：%s" % a.glob)
        return 1

    S, A, R, S2, D, U = [], [], [], [], [], []
    skip_move = skip_bad = 0
    per_file = []

    for p in files:
        rows = load(p)
        n_ok = 0
        for i, r in enumerate(rows):
            act = r.get("action")
            if act is None:
                continue
            act = int(act)
            if a.no_move and not (9 <= act <= 21 and act != 15):
                skip_move += 1
                continue
            v = r.get("obs")
            if not v or len(v) != FS_DIM:
                skip_bad += 1
                continue
            v = np.asarray(v, dtype=np.float32)
            if not np.all(np.isfinite(v)):
                skip_bad += 1
                continue
            # 下一帧同 episode 同动作流
            nx = v
            for j in range(i + 1, min(i + 4, len(rows))):
                w = rows[j].get("obs")
                if rows[j].get("ep") != r.get("ep"):
                    break
                if w and len(w) == FS_DIM:
                    w = np.asarray(w, dtype=np.float32)
                    if np.all(np.isfinite(w)):
                        nx = w
                    break
            hp_o0, hp_o1 = r.get("hp_o"), None
            hp_s0, hp_s1 = r.get("hp_s"), None
            for j in range(i + 1, min(i + 8, len(rows))):
                if rows[j].get("ep") != r.get("ep"):
                    break
                if rows[j].get("hp_o") is not None:
                    hp_o1, hp_s1 = rows[j]["hp_o"], rows[j]["hp_s"]
                    break
            rew = 0.0
            if None not in (hp_o0, hp_o1, hp_s0, hp_s1):
                rew = 100.0 * (hp_o0 - hp_o1) - 60.0 * (hp_s0 - hp_s1)
            if a.only_hit and rew <= 0:
                continue
            S.append(v); A.append(act); R.append(rew)
            S2.append(nx); D.append(0.0); U.append(1.0)
            n_ok += 1
        per_file.append((os.path.basename(p), len(rows), n_ok))

    if not S:
        print("[fs_npz] 没有可用样本（丢移动 %d / 丢坏帧 %d）" % (skip_move, skip_bad))
        return 2

    S = np.stack(S); A = np.asarray(A, dtype=np.int64)
    R = np.asarray(R, dtype=np.float32); S2 = np.stack(S2)
    D = np.asarray(D, dtype=np.float32); U = np.asarray(U, dtype=np.float32)

    hist = {}
    for x in A:
        hist[int(x)] = hist.get(int(x), 0) + 1
    print("[fs_npz] 文件 %d 个，样本 %d（丢移动 %d / 丢坏帧 %d）"
          % (len(files), len(A), skip_move, skip_bad))
    for nm, nr, nk in per_file:
        print("   %-28s 行 %6d → 用 %5d" % (nm, nr, nk))
    print("[fs_npz] 维度 %d" % S.shape[1])
    print("[fs_npz] 动作分布 %s" % dict(sorted(hist.items())))
    print("[fs_npz] 多数类基线 acc = %.3f   动作种类 = %d"
          % (max(hist.values()) / float(len(A)), len(hist)))
    print("[fs_npz] 奖励：均值 %.4f / 正 %d / 负 %d / 零 %d"
          % (R.mean(), int((R > 0).sum()), int((R < 0).sum()), int((R == 0).sum())))
    # 体检：多少维有非零方差
    sd = S.std(axis=0)
    print("[fs_npz] 有方差的维 %d/%d，零方差维 %s"
          % (int((sd > 1e-6).sum()), S.shape[1],
             [i for i in range(S.shape[1]) if sd[i] <= 1e-6]))

    os.makedirs(os.path.dirname(os.path.abspath(a.out)), exist_ok=True)
    np.savez_compressed(a.out, states=S, actions=A, rewards=R,
                        next_states=S2, dones=D, usable=U)
    print("[fs_npz] 写出 %s" % os.path.abspath(a.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
