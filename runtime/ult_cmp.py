import sys, time
sys.path.insert(0, 'runtime')
import nrtnet, orb_mem, nrt_actions as A

c = nrtnet.ActClient()


def refill(want=4, tries=60):
    for _ in range(tries):
        if (orb_mem.get(force=True) or 0) >= want:
            return True
        c.send("act1 10")
        time.sleep(0.85)
    return (orb_mem.get(force=True) or 0) >= want


def trial(name, fn, hold=1.6):
    refill()
    a = orb_mem.get(force=True)
    fn()
    time.sleep(hold)
    b = orb_mem.get(force=True)
    d = None if (a is None or b is None) else b - a
    print("  %-26s orbs %s->%s  d=%s" % (name, a, b, d))
    return d


# 精确对照 ult_test2 里成功过的那一段：act1 10 -> 150ms -> combo 2 900
def c1_hold_c2_gap150():
    c.send("act1 10"); time.sleep(0.15); c.send("combo 2 900")


def c1_hold_c2_gap300():
    c.send("act1 10"); time.sleep(0.30); c.send("combo 2 900")


def tap1_hold_c2_gap150():
    c.send("tap 1"); time.sleep(0.15); c.send("combo 2 900")


print("[ult] 三种写法对照（每个前面都先把 orbs 攒回 4）")
trial("act1 10 +150ms combo2 900", c1_hold_c2_gap150)
trial("act1 10 +300ms combo2 900", c1_hold_c2_gap300)
trial("tap  1  +150ms combo2 900", tap1_hold_c2_gap150)
c.close()
