import numpy as np, os, collections
for f in ("../data/bc_atk_v18nf.npz","../data/bc_atk_v17nf.npz"):
    if not os.path.exists(f): print(f,"MISS"); continue
    z=np.load(f); S=z["states"]
    print("==",os.path.basename(f),S.shape)
    for i in (0,1,2,3,4,5,6,7,19):
        col=S[:,i]; u=np.unique(col)
        print("  idx%2d uniq=%d min=%.4f max=%.4f  top=%s"%(i,len(u),col.min(),col.max(),
              collections.Counter(np.round(col,3)).most_common(4)))
