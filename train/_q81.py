import numpy as np
d = np.load("../data/bc_atk_all_obs42_v4.npz", allow_pickle=True)
R = d["rewards"]; D = d["dones"]
print("rewards min %.4f max %.4f mean %.4f std %.4f" % (R.min(), R.max(), R.mean(), R.std()))
print("dones sum", int(D.sum()), "len", len(D))
print("分位", np.percentile(R, [1,50,99]))
