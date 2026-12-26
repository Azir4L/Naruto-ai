# -*- coding: utf-8 -*-
"""_e2 -- 给 eval_bc.py 加 --split-key time（按采集时间前缀留出）。

动机（docs/BC_TEMPORAL_HOLDOUT.md）：`--split-key group` 是随机分组切分，同一批连续采集
的不同局开局几乎一样，验证集会撞上训练集的近邻。实测同一 checkpoint：
    随机分组切分  balacc 0.741
    时间双向留出  balacc 0.500 / 0.403
两者差 0.24~0.34，全部来自「同期局面」。以后报数必须能一条命令跑出时间留出。
"""
import io, ast

P = "eval_bc.py"
s = io.open(P, encoding="utf-8").read()

# 1) CLI 增加 time 选项
old_cli = '''    ap.add_argument("--split-key", choices=["group", "file"], default="group",
                    help="group=文件名#局号；file=只留文件名（最严格）")'''
new_cli = '''    ap.add_argument("--split-key", choices=["group", "file", "time"], default="group",
                    help="group=文件名#局号；file=只留文件名（最严格）；"
                         "time=按采集时间前缀留出（断开时间相邻，最接近真实泛化）")
    ap.add_argument("--time-cut", default="",
                    help="--split-key time 的分界前缀（如 14 表示 teach-1108-14* 之后全部留出）；"
                         "留空则自动取中位数")'''
assert s.count(old_cli) == 1, "cli %d" % s.count(old_cli)
s = s.replace(old_cli, new_cli)

# 2) 切分逻辑
old_split = '''    elif files is not None:
        _g = np.asarray(files)'''
new_split = '''    elif files is not None and a.split_key == "time":
        # ★ 2026-11-08：按文件名里的 teach-YYYY-MMDD-HHMMSS- 时间戳切分。
        #   理由见 docs/BC_TEMPORAL_HOLDOUT.md：同一批连续采集的局开局几乎相同，
        #   随机分组切分会被「同期近邻」抬高 0.24~0.34 平衡 acc。
        def _ts(x):
            x = str(x)
            try:
                if "teach-" in x:
                    x = x.split("teach-")[-1]
                return x[:11]          # 形如 1108-143850
            except Exception:
                return ""
        _t = np.array([_ts(x) for x in files])
        uniq_t = sorted(set(_t.tolist()))
        cut = a.time_cut
        if not cut:
            cut = uniq_t[len(uniq_t) // 2] if uniq_t else ""
        va = np.array([i for i, v in enumerate(_t.tolist()) if v >= cut], dtype=int)
        tr = np.array([i for i, v in enumerate(_t.tolist()) if v < cut], dtype=int)
        print("[eval] 按时间切分：cut=%s  时间前缀 %d 个（%s … %s）"
              % (cut, len(uniq_t), uniq_t[0] if uniq_t else "", uniq_t[-1] if uniq_t else ""))
    elif files is not None:
        _g = np.asarray(files)'''
assert s.count(old_split) == 1, "split %d" % s.count(old_split)
s = s.replace(old_split, new_split)

ast.parse(s)
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched eval_bc.py", len(s))
