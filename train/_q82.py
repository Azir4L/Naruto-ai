import glob, json
import numpy as np
fp = sorted(glob.glob("../.cap/*204910-cnfix3*.jsonl"))[-1]
rs=[]
for l in open(fp, encoding="utf-8"):
    l=l.strip()
    if not l: continue
    try: o=json.loads(l)
    except: continue
    if isinstance(o,dict) and o.get("reward") is not None:
        rs.append(float(o["reward"]))
a=np.array(rs)
print("n", len(a), "min %.4f max %.4f mean %.4f" % (a.min(), a.max(), a.mean()))
print("分位", np.percentile(a,[1,50,95,99,99.9]))
print(">10 的条数", int((a>10).sum()), ">100", int((a>100).sum()))
big = np.argsort(a)[-5:]
for i in big: print("  ", i, a[i])
