import collections, time
import autoplay as AP, nrt_actions as A
WHY = collections.Counter()
_orig = AP.Expert.pick_skill
def patched(self, st, now):
    r = _orig(self, st, now)
    if r is None:
        dist = st["dist"]; orbs = st.get("orbs", 4) or 0
        for nm in AP.PRIORITY:
            rr = self.reach_of(nm)
            if not rr or rr <= 0:
                WHY["no_reach:"+nm] += 1; continue
            if dist is not None and dist > rr:
                WHY["far:"+nm] += 1; continue
            if AP.DASH.get(nm,0.0) > 0 and nm != "attack" and dist is not None and dist < AP.DASH_MIN:
                WHY["close:"+nm] += 1; continue
            if orbs < A.min_orbs(AP.NAME_IDX[nm]):
                WHY["orbs:"+nm] += 1; continue
            left = AP.cd_of(nm) - (now - self.last.get(nm, -1e9))
            if left > 0:
                WHY["cd:"+nm] += 1; continue
            WHY["OK:"+nm] += 1
    else:
        WHY["pick:"+r] += 1
    return r
AP.Expert.pick_skill = patched
AP.run(n=120, hz=10.0, tag="dbgwhy", episodes=1, explore=1.0, bands=[0.6,1.2,2.0,3.0], real_cd=True)
print("\n=== WHY ===")
for k,v in WHY.most_common(30): print("  %-24s %d" % (k,v))

