import numpy as np
d = np.load("../data/bc_atk_all_obs42_v5.npz", allow_pickle=True)
print("keys:", list(d.keys()))
for k in d.keys():
    try: print("  %-10s %s %s" % (k, d[k].shape, d[k].dtype))
    except Exception as e: print("  %-10s ERR %s" % (k, e))
if "dones" in d:
    dn = np.asarray(d["dones"])
    print("dones=1 的条数:", int((dn > 0.5).sum()), "/", len(dn))
R = np.asarray(d["rewards"], np.float32)
print("reward min %.2f max %.2f mean %.3f  >50 的 %d" % (R.min(), R.max(), R.mean(), int((R>50).sum())))
