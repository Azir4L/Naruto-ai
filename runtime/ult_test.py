"""测侠隐佐助的奥义释放方式与扣点行为。

用户给的规则（2026-11-07）：
  奥义绝大部分是 4 点；
  三种释放方式，互不相同：
    A) c1 + c2 长按   向前抓取，可接 c3
    B) c2 长按        不可接技能
    C) c3 + c2 长按   出伤最快，不可接
  c3c2 / c3a 都是三技能的派生，**不消耗奥义点**；
  c1a 与「c1 + 长按 a」不同；c3a 与「c3 + 长按 a」不同；
  c1a 后摇阶段可以再接平 a 派生。

所以本脚本要测三件事：
  1) skill2（= 奥义键位）**短按**会不会扣点、扣几点
  2) pair(c1, c2) 后**第二个键长按**是否触发奥义（当前实现是 55ms 短按 → 应该不会）
  3) c3c2 / c3a 到底扣不扣点（用户说不扣，要验证）

判据：内存 orb（`orb_mem.get()`，编码 mem = orbs+5，9→4 点）。
每次都先把 orbs 复位到 4（面板「复位」不改 orbs，靠打/挨打变化，因此只记录变化量）。
"""
import sys, time
sys.path.insert(0, 'runtime')
import relaunch as R
import nrtread as NR
import orb_mem as OM
import nrtnet as NN

def orbs():
    try:
        return OM.get()
    except Exception as e:
        return None

def settle(sec=0.9):
    time.sleep(sec)

def test(name, fn, expect=None):
    o0 = orbs()
    fn()
    settle()
    o1 = orbs()
    d = None if (o0 is None or o1 is None) else (o1 - o0)
    print("  %-26s orbs %s -> %s   Δ=%s%s"
          % (name, o0, o1, d,
             "" if expect is None else ("  (期望 %s)" % expect)))
    return d

def main():
    NR.reset_reader()
    rd = NR.Reader()
    print("pid", rd.pid())
    act = NN.ActClient()
    print("orbs 起点", orbs())

    # 0) 复位一次，保证双方满血
    R.tap(1024, 88); time.sleep(2.0)
    print("复位后 orbs", orbs())

    # 1) 短按奥义键位（skill2 = 按钮 2）
    test("短按 skill2(奥义键)", lambda: act.send("act1 11"), "若为奥义应 -4")

    # 2) 三技能短按
    test("短按 skill3", lambda: act.send("act1 12"), "普通技能应 0")

    # 3) c3c2（三技能→二技能，短按两次）
    test("c3c2 短两次", lambda: act.send("act1 20"), "用户说不扣")

    # 4) c3a（三技能→普攻）
    test("c3a 短两次", lambda: act.send("act1 21"), "用户说不扣")

    # 5) 长按奥义键（combo 2 600ms）—— 当前协议支持 hold
    test("长按 skill2 600ms", lambda: act.send("combo 2 600"), "若为奥义应 -4")

    # 6) c1 短 + c2 长按（pair 无法表达长按，分开发）
    def c1_then_hold_c2():
        act.send("act1 10")          # skill1 短按
        time.sleep(0.12)
        act.send("combo 2 600")      # 二技能长按
    test("c1→c2长按(奥义A)", c1_then_hold_c2, "若为奥义应 -4")

    # 7) c3 短 + c2 长按
    def c3_then_hold_c2():
        act.send("act1 12")
        time.sleep(0.12)
        act.send("combo 2 600")
    test("c3→c2长按(奥义C)", c3_then_hold_c2, "若为奥义应 -4 且出伤最快")

    act.close()
    print("\n[note] 起点 orbs 若不是 4，先打几发/复位再测；Δ 才是判据。")

if __name__ == "__main__":
    main()
