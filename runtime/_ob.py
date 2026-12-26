import sys, time
sys.path.insert(0, '.')
import pos_live as P, nrt_hold as NH, nrtread as NR
NR.open_reader()
bad = []
t0 = time.time()
last = 0.0
while time.time() - t0 < 12:
    st = P.read()
    s = st["self"]
    if abs(s[0]) > P.SPAN_X + 0.05 or abs(s[1] - s[2]) > 0.35:
        bad.append((round(time.time()-t0,3), s, st["hself"]))
    if time.time() - last >= 0.35:
        last = time.time()
        try: NH.press(9, 9)
        except Exception: pass
    time.sleep(0.06)
print("bad frames", len(bad))
for b in bad[:15]:
    print("  t=%.3f self=%s hself=%s" % b)
print("clean", P.clean_stats())
