import json,io,collections
p="../.cap/teach-1113-124713-orbchk2.jsonl"
rows=[json.loads(l) for l in io.open(p,encoding="utf-8") if l.strip()]
print("rows",len(rows))
print("obs[3] ",collections.Counter(round(r["obs"][3],3) for r in rows).most_common(5))
print("obs[4] ",collections.Counter(round(r["obs"][4],3) for r in rows).most_common(5))
print("log orbs   ",collections.Counter(r.get("orbs") for r in rows).most_common(5))
print("log orbs_o ",collections.Counter(r.get("orbs_o") for r in rows).most_common(5))
no=[r for r in rows if r.get("orbs_o") is not None]
ok=sum(1 for r in no if abs(r["obs"][4]*4.0-float(r["orbs_o"]))<0.01)
print("obs[4]*4==orbs_o: %d / %d  (None %d)"%(ok,len(no),len(rows)-len(no)))
print("obs[3]*4==orbs  : %d / %d"%(sum(1 for r in rows if r.get("orbs") is not None and abs(r["obs"][3]*4.0-float(r["orbs"]))<0.01),
                                sum(1 for r in rows if r.get("orbs") is not None)))
