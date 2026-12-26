import json,io,collections,os
p="../.cap/teach-1113-124532-orbchk.jsonl"
rows=[json.loads(l) for l in io.open(p,encoding="utf-8") if l.strip()]
print("rows",len(rows))
print("obs[3] ",collections.Counter(round(r["obs"][3],3) for r in rows).most_common(6))
print("obs[4] ",collections.Counter(round(r["obs"][4],3) for r in rows).most_common(6))
print("log orbs   ",collections.Counter(r.get("orbs") for r in rows).most_common(6))
print("log orbs_o ",collections.Counter(r.get("orbs_o") for r in rows).most_common(6))
ok=sum(1 for r in rows if r.get("orbs_o") is not None and abs(r["obs"][4]*4.0-float(r["orbs_o"]))<0.01)
no=sum(1 for r in rows if r.get("orbs_o") is not None)
print("obs[4]*4 == orbs_o :",ok,"/",no,"  (None count",len(rows)-no,")")
