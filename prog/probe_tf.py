# -*- coding: utf-8 -*-
"""只走 nrtclass --class KHTransform（安全），绕开 KHPlayerActor（会杀进程），
用四向 adb input swipe 差分定位活体 transform。"""
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, os.pardir, "runtime")
sys.path.insert(0, RT)
os.chdir(RT)

import transform as T          # noqa: E402
import relaunch as RL          # noqa: E402

pid = int(RL.pid())
print("[pid]", pid)

rd = T.reader()
try:
    kl, objs = T._nrt_objs(pid, "KHTransform", top=3, limit=400)
    print("[klass] %#x  objs=%d" % (kl, len(objs)))
    live = []
    bad = 0
    for a in objs:
        try:
            if T.u64(rd, a) == kl:
                live.append(a)
            else:
                bad += 1
        except Exception:
            bad += 1
    print("[head==kl] %d  bad=%d" % (len(live), bad))

    tot = {}
    detail = []
    for dx, dy, nm in ((340, 0, "E"), (-340, 0, "W"), (0, -340, "N"), (0, 340, "S")):
        A = T._snap(rd, live)
        ok = T._drag(dx, dy, ms=1600)
        time.sleep(0.65)
        B = T._snap(rd, live)
        mv = []
        for t in A:
            if t not in B:
                continue
            a, b = A[t], B[t]
            if not a or not b:
                continue
            if any(abs(float(x)) > T.POS_MAX for x in a) or \
               any(abs(float(x)) > T.POS_MAX for x in b):
                continue
            m = max(abs(b[i] - a[i]) for i in range(3))
            if m > 0.05:
                tot[t] = tot.get(t, 0.0) + m
                mv.append((m, t, a, b))
        mv.sort(reverse=True)
        detail.append((nm, ok, mv[:4]))
        print("[%s] drag_ok=%s movers=%d top=%s" %
              (nm, ok, len(mv),
               [(round(x[0], 3), "%#x" % x[1]) for x in mv[:4]]))

    print("--- 累计 top 8 ---")
    for t, s in sorted(tot.items(), key=lambda kv: -kv[1])[:8]:
        print("   %#x  sum=%.3f  pos=%s" % (t, s, T._pos(rd, t)))
finally:
    rd.close()
