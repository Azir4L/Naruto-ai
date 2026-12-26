"""奥义三形式隔离测试：每种形式独立测，测前把 orbs 恢复到 4。

恢复手段：打木桩（技能命中会攒奥义点），逐拍检测 orb_mem 直到回到 4。
"""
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
def diff(a, b): return float(np.abs(a.astype(np.float32) - b.astype(np.float32)).mean())

def refill(act, want=4, tries=40):
    """打木桩把 orbs 攒回 want。返回最终 orbs。"""
    R.tap(1085, 490) if False else None
    for i in range(tries):
        o = orbs()
        if o is not None and o >= want: return o
        act.send("act1 10")     # skill1 命中攒点
        time.sleep(0.55)
    return orbs()

def isolate(name, fn, act):
    o = refill(act)
    if o is None or o < 4:
        print("  %-22s 跳过（orbs 只能到 %s）" % (name, o)); return
    a = grab()
    fn()
    time.sleep(0.12)
    b = grab()
    time.sleep(1.4)
    o2 = orbs()
    print("  %-22s 起 orbs=%s  终 orbs=%s  Δ=%s   帧差 %.2f"
          % (name, o, o2, (None if o2 is None else o2 - o), diff(a, b)))

def main():
    NR.reset_reader(); rd = NR.Reader(); print("pid", rd.pid())
    act = NN.ActClient()
    # 敌人挪到身边方便命中
    R.tap(72, 504); time.sleep(0.6); R.tap(1085, 490); time.sleep(0.8); R.tap(1344, 392); time.sleep(0.4)
    R.tap(1024, 88); time.sleep(2.0)
    print("初始 orbs", orbs())

    isolate("A) c1 + c2长按", lambda: (act.send("act1 10"), time.sleep(0.15), act.send("combo 2 900")), act)
    isolate("B) c2长按 alone", lambda: act.send("combo 2 900"), act)
    isolate("C) c3 + c2长按", lambda: (act.send("act1 12"), time.sleep(0.15), act.send("combo 2 900")), act)
    isolate("D) c3 + c2长按(短gap)", lambda: (act.send("act1 12"), time.sleep(0.30), act.send("combo 2 1200")), act)
    act.close()

if __name__ == "__main__":
    main()
