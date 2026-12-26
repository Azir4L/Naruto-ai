import glob, json
fp = sorted(glob.glob("../.cap/*204910-cnfix3*.jsonl"))[-1]
rows=[]
for l in open(fp, encoding="utf-8"):
    l=l.strip()
    if not l: continue
    try: o=json.loads(l)
    except: continue
    if isinstance(o,dict): rows.append(o)
for idx in (1352, 1903, 7006):
    lo=max(0,idx-3); hi=min(len(rows), idx+4)
    print("--- idx", idx, "---")
    for j in range(lo,hi):
        r=rows[j]
        print("  %d %-8s dmg=%.4f hit=%s hp_o=%.4f rw=%.4f" % (
            j, r.get("aname"), float(r.get("dmg") or 0), r.get("hit"),
            float(r.get("hp_o") or 0), float(r.get("reward") or 0)))
