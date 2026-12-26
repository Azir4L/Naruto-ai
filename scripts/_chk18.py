import zipfile, sys
z = zipfile.ZipFile(sys.argv[1])
def has(name, pats):
    try: t = z.read(name).decode("utf-8", "replace")
    except KeyError: return ["<missing>"]
    return [p for p in pats if p not in t]
checks = [
 ("naruto-ai/docs/BC_SCORE_FORENSICS.md", ["## 十八、","### 18.5","|Δ|/2se = 0.17","59.7%","--hitstun-fix"]),
 ("naruto-ai/HANDOFF_1112B.md", ["优先级 0：","让 `age`","8.2 倍","AID_NAME"]),
 ("naruto-ai/train/build_bc_atk.py", ["--hitstun-fix","_hitstun_age","hs_fixed"]),
 ("naruto-ai/runtime/autoplay.py", ["AID_NAME.setdefault(8","_BC_FOLDED","_pred_in"]),
 (".tmp/ab_hs.py", ["受击自由拍"]),
 (".tmp/h9n_stats.py", ["2se"]),
]
bad = 0
for name, pats in checks:
    miss = has(name, pats)
    if miss:
        bad += 1; print("MISS", name, "->", miss)
    else:
        print("OK  ", name, "(%d pats)" % len(pats))
print("bad", bad)
