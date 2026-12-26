"""奥义点字段 `0x7da6b4664ca8` 的活体验证（v29）

来历
  orb_seq_all2.py 扫了 2.3 GB 匿名段，跑完整 7 点链
      A(orbs=4) B(3) C(2) D(1) E(0) F(复位→4) G(静置 2s→4)
  并用「F==A 且 G==F」剔除计时器与堆页复用。
  唯一幸存：0x7da6b4664ca8，值 [9,8,7,6,5]，F=9 G=9。
  → value = orbs + 5

本脚本要回答的三个问题
  Q1 偏移 +5 是否稳定（不是某一次巧合）
  Q2 命中 +1 是否让值同步 +1
  Q3 复位回满时是否回到 9，静置是否恒定

判据
  - 每步视觉确认（连续两次一致）
  - 每步同时读内存，直接对照
  - 任一步不符立刻打印并继续（要看清全貌，不中途退出）
"""
import time

import fastshot as F
import nrt_state as S
import nrtnet
import orb_arena as OA
import panel as P
import relaunch as R

ADDR = 0x7da6b4664ca8
OFFSET = 5          # 期望 value == orbs + OFFSET
CD_SUB = 5.2


def rd1(rd, a=ADDR):
    try:
        return rd.read_i32([a])[0]
    except Exception:
        return None


def drop(act, want):
    P.set_switch(P.SW_ENEMY_ATK, True)
    R.tap(*P.CLOSE)
    time.sleep(0.3)
    before = F.state()["orbs"]
    t0 = time.time()
    got = False
    while time.time() - t0 < 6.0:
        act.send("tap 4")
        time.sleep(0.08)
        if F.state()["orbs"] < before:
            got = True
            break
    P.set_switch(P.SW_ENEMY_ATK, False)
    R.tap(*P.CLOSE)
    time.sleep(0.4)
    ok, n, _ = OA.orbs_stable(want, tries=18, gap=0.16)
    return ok and got, n


def hit(act, want):
    P.summon_enemy()
    time.sleep(0.4)
    for _ in range(6):
        act.send("tap 1")
        time.sleep(1.2)
        ok, n, _ = OA.orbs_stable(want, tries=6, gap=0.16)
        if ok:
            return True, n
    return False, F.state()["orbs"]


def show(tag, rd):
    orbs = F.state()["orbs"]
    v = rd1(rd)
    d = None if v is None else v - orbs
    flag = "OK " if d == OFFSET else "差异 %s" % d
    print("  %-16s orbs=%d  mem=%-6s (mem-orbs=%-5s) %s" % (tag, orbs, v, d, flag))
    return orbs, v, d


def main():
    rd = S.reader()
    if rd is None:
        print("!! nrtread 未连接")
        return
    act = nrtnet.ActClient()
    P.set_switch(P.SW_INF_FIRE, False)
    P.set_switch(P.SW_ENEMY_ATK, False)

    rows = []
    R.tap(*P.HUD_RESET, wait=2.0)
    OA.orbs_stable(4, tries=18, gap=0.16)
    rows.append(show("Q3 reset=4", rd))
    time.sleep(2.0)
    rows.append(show("Q3 静置 2s", rd))
    time.sleep(3.0)
    rows.append(show("Q3 静置 5s", rd))

    for want in (3, 2, 1, 0):
        ok, n = drop(act, want)
        print("   降点 -> %s（实际 %d）" % (ok, n))
        if not ok:
            print("   !! 降点失败，停止")
            break
        time.sleep(CD_SUB)
        rows.append(show("Q1 sub=%d" % n, rd))

    # 命中 +1（从当前点数往上）
    cur = F.state()["orbs"]
    for want in (cur + 1, cur + 2):
        if want > 4:
            break
        ok, n = hit(act, want)
        print("   命中 -> %s（实际 %d）" % (ok, n))
        if not ok:
            break
        rows.append(show("Q2 hit=%d" % n, rd))

    R.tap(*P.HUD_RESET, wait=2.0)
    OA.orbs_stable(4, tries=18, gap=0.16)
    rows.append(show("Q3 复位=4", rd))
    time.sleep(2.5)
    rows.append(show("Q3 静置", rd))

    okn = sum(1 for o, v, d in rows if d == OFFSET)
    print("\n=== 汇总：%d/%d 满足 mem == orbs + %d ===" % (okn, len(rows), OFFSET))
    for o, v, d in rows:
        print("   orbs=%d mem=%s delta=%s" % (o, v, d))
    act.close()


if __name__ == "__main__":
    main()
