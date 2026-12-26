import numpy as np
d = np.load("../data/bc_atk_all_obs42_v4.npz", allow_pickle=True)
print("keys:", list(d.keys()))
for k in d.keys():
    print(" ", k, getattr(d[k], "shape", None), d[k].dtype)
