import json, collections, io
p = r"..\.cap\teach-1108-062056-why1.jsonl"
rows = [json.loads(l) for l in io.open(p, encoding="utf-8")]
print("rows", len(rows), "has why", "why" in rows[0])
still = [r for r in rows if r["aname"] == "still"]
print("still", len(still), "/", len(rows))
print("why dist:", collections.Counter(r.get("why") for r in still))
print("all why:", collections.Counter(r.get("why") for r in rows))
act = collections.Counter(r["aname"] for r in rows)
print("actions", act.most_common(12))
print("attack", act.get("attack", 0))
