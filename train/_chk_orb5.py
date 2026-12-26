import json,io,collections
p="../.cap/teach-1113-124905-probe_orb.jsonl"
rows=[json.loads(l) for l in io.open(p,encoding="utf-8") if l.strip()]
print("rows",len(rows),"keys has orbs_o?", "orbs_o" in rows[0])
print("obs[4]",collections.Counter(round(r["obs"][4],3) for r in rows).most_common(4))
print("orbs",collections.Counter(r.get("orbs") for r in rows).most_common(4))
print("orbs_o",collections.Counter(r.get("orbs_o") for r in rows).most_common(4))
print("sample", {k:rows[0].get(k) for k in ("orbs","orbs_o")})
