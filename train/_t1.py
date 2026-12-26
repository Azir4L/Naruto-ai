# -*- coding: utf-8 -*-
"""_t1 -- train_bc_num.py 支持 --split-key time（按采集时间前缀切分）。

动机：docs/BC_TEMPORAL_HOLDOUT.md 里 `eval_bc --split-key time` 拿到的 0.752 是假数
（checkpoint 训的时候见过晚期批次）。要得到真实泛化数字，必须**训练时也按时间切**。
`_r1.py` 手工验证过：early->late balacc 0.500 / late->early 0.403，
而随机分组切分是 0.741 —— 差 0.24~0.34 全来自「同期局面近邻」。
"""
import io, ast

P = "train_bc_num.py"
s = io.open(P, encoding="utf-8").read()

old_doc = '''    if groups is None:
        print("[bc_num] !! 数据没有 groups，按帧切分会虚高指标（建议重建 npz）")
        return None, None
    g = np.asarray(groups)
    if key == "file":
        g = np.array([str(x).split("#")[0] for x in g])'''
new_doc = '''    if groups is None:
        print("[bc_num] !! 数据没有 groups，按帧切分会虚高指标（建议重建 npz）")
        return None, None
    g = np.asarray(groups)
    if key == "time":
        # ★ 2026-11-08：按文件名里的 teach-YYYY-MMDD-HHMMSS- 时间戳切分。
        #   比 key="file" 更硬：file 只保证「没见过这份日志」，但同一天连续采的
        #   几份日志开局几乎相同（同对手、同复位、同召唤贴身），仍然互为近邻。
        #   实测同一批 1479 样本：随机分组 balacc 0.741，时间留出 0.500/0.403。
        def _ts(x):
            x = str(x)
            return (x.split("teach-")[-1] if "teach-" in x else x)[:11]
        t = np.array([_ts(x) for x in g])
        uniq_t = np.array(sorted(set(t.tolist())))
        n_val_t = max(1, int(round(len(uniq_t) * val_split)))
        val_t = set(uniq_t[-n_val_t:].tolist())        # 留出最晚的若干时间片
        va = np.array([i for i, x in enumerate(t) if x in val_t], dtype=np.int64)
        tr = np.array([i for i, x in enumerate(t) if x not in val_t], dtype=np.int64)
        print("[bc_num] 时间切分：%d 个时间片（%s … %s）→ val %d 片 / train %d 片（样本 %d / %d）"
              % (len(uniq_t), uniq_t[0] if len(uniq_t) else "",
                 uniq_t[-1] if len(uniq_t) else "",
                 len(val_t), len(uniq_t) - len(val_t), len(va), len(tr)))
        return tr, va
    if key == "file":
        g = np.array([str(x).split("#")[0] for x in g])'''
assert s.count(old_doc) == 1, "doc %d" % s.count(old_doc)
s = s.replace(old_doc, new_doc)

old_cli = '''    ap.add_argument("--split-key", choices=["group", "file"], default="group",
                    help="分组键：group=文件名#局号（留出没见过的局）；"
                         "file=只留文件名（留出没见过的采集会话，最严格）")'''
new_cli = '''    ap.add_argument("--split-key", choices=["group", "file", "time"], default="group",
                    help="切分键：group=文件名#局号（留出没见过的局）；"
                         "file=只留文件名（留出没见过的采集会话）；"
                         "time=按采集时间前缀留出最晚的若干时间片（最接近真实泛化，"
                         "见 docs/BC_TEMPORAL_HOLDOUT.md）")'''
assert s.count(old_cli) == 1, "cli %d" % s.count(old_cli)
s = s.replace(old_cli, new_cli)

ast.parse(s)
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched train_bc_num.py", len(s))
