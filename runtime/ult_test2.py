"""奥义释放测试 v2：同时记 orbs 与画面帧差，先证明输入落地再判扣点。"""
import sys, time
sys.path.insert(0, 'runtime')
import numpy as np
import relaunch as R
import nrtread as NR
import orb_mem as OM
import nrtnet as NN

def orbs():
    try: return OM.get()
    except Exception: return None

def grab(): return R.grab()

def diff(a, b):
    return float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())

def trial(name, fn, settle=0.10, hold=1.2):
    a = grab(); o0 = orbs()
    fn()
    time.sleep(settle)
    b = grab()
    time.sleep(hold)
    o1 = orbs()
    d = None if (o0 is None or o1 is None) else (o1 - o0)
    print("  %-24s 帧差 %6.2f   orbs %s->%s Δ=%s" % (name, diff(a, b), o0, o1, d))

def main():
    NR.reset_reader()
    rd = NR.Reader(); print("pid", rd.pid())
    act = NN.ActClient()
    R.tap(1024, 88); time.sleep(2.0)
    print("复位后 orbs", orbs())

    trial("基准: 站着不动", lambda: None)
    trial("act1 12 (skill3短)", lambda: act.send("act1 12"))
    trial("act1 11 (skill2短)", lambda: act.send("act1 11"))
    trial("combo 2 600 (二键长按)", lambda: act.send("combo 2 600"))
    trial("combo 2 1200", lambda: act.send("combo 2 1200"))

    def c1_hold_c2():
        act.send("act1 10"); time.sleep(0.15); act.send("combo 2 900")
    trial("c1 + c2长按(A)", c1_hold_c2)

    def c2_hold():
        act.send("combo 2 900")
    trial("c2长按 alone(B)", c2_hold)

    def c3_hold_c2():
        act.send("act1 12"); time.sleep(0.15); act.send("combo 2 900")
    trial("c3 + c2长按(C)", c3_hold_c2)

    act.close()

if __name__ == "__main__":
    main()
