import numpy as np, collections
z = np.load("../data/bc_atk_all_obs42_v7.npz", allow_pickle=True)
g = np.asarray(z["groups"])
def ts(x):
    x = str(x)
    if "teach-" in x: x = x.split("teach-")[-1]
    return x[:11]
t = np.array([ts(x) for x in g])
uniq = sorted(set(t.tolist()))
print("groups %d  时间前缀 %d" % (len(g), len(uniq)))
print("最早 %s … 最晚 %s" % (uniq[0], uniq[-1]))
# train_bc_num --split-key time --val-split 0.15 会留出最晚 round(83*0.15)=12 个
n_val_t = max(1, int(round(len(uniq) * 0.15)))
val_t = set(uniq[-n_val_t:])
va = np.array([v in val_t for v in t])
print("train_bc_num 15%%: val 时间片 %d/%d  val 样本 %d / %d" % (n_val_t, len(uniq), va.sum(), len(va)))
print("  cut =", sorted(val_t)[0])
# eval_bc 默认 cut = 中位数 -> 后 50%
cut = uniq[len(uniq)//2]
va2 = np.array([v >= cut for v in t])
print("eval_bc 中位数: cut=%s val 样本 %d / %d" % (cut, va2.sum(), len(va2)))
