import json,glob,io,os,collections
import numpy as np
# 用日志直接核：obs[3]*4 是否等于 log orbs
p="../.cap/teach-1113-111314-duel2.jsonl"
rows=[json.loads(l) for l in io.open(p,encoding="utf-8") if l.strip()]
print("rows",len(rows))
ok=bad=0
mis=collections.Counter()
for r in rows:
    o=r.get("obs"); orbs=r.get("orbs")
    if not o or orbs is None: continue
    v=o[3]*4.0
    if abs(v-float(orbs))<0.01: ok+=1
    else:
        bad+=1
        mis[(round(v,2),orbs)]+=1
print("obs[3]*4 == log orbs : ok",ok,"bad",bad)
print("mismatch top",mis.most_common(6))
# idx4
c=collections.Counter(round(r["obs"][4],3) for r in rows if r.get("obs"))
print("obs[4] dist",c.most_common(6))
co=collections.Counter(r.get("orbs_o") for r in rows)
print("log orbs_o dist",co.most_common(6))
