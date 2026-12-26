import numpy as np
for tag in ["v5","v6"]:
    d = np.load("../data/bc_atk_all_obs42_%s.npz" % tag, allow_pickle=True)
    R = np.asarray(d["rewards"], np.float32)
    D = np.asarray(d["dones"], np.float32)
    print("%s  n=%d  R min %.2f max %.2f mean %.3f  >50 的 %d  dones=1 %d"
          % (tag, len(R), R.min(), R.max(), R.mean(), int((R>50).sum()), int((D>0.5).sum())))
