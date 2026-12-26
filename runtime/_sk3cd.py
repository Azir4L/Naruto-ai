# -*- coding: utf-8 -*-
r"""测 skill3（官方名「天守御劫」，官方 CD 1.0）的真实重复可用间隔。

背景（docs/OFFICIAL_TABLES.md）：
  904640201 天守御劫 CD 1.0 —— 点奥义键，须佐能乎格挡攻击后释放千鸟流击飞周围目标，
  格挡成功会恢复半格能量条。
项目里 COOLDOWN["skill3"]=8.0（当普通三技能当退避用），可能压了 8 倍。

做法：关闭无尽火力（否则 CD 不存在）→ 召唤敌人 → 每 GAP 秒按一次 act1 12，
      连按 N 次，记录每次是否掉血。看命中分布反推真实可用间隔。
注意：`Expert.dir_facing` 是实例方法，这里用本地等价实现。
"""
import sys
import time

sys.path.insert(0, ".")
import field_norm as FN
import htable as HT
import nrt_hold as H
import nrtnet as NN
import panel as P
import pos_live as PM

GAP = 0.40
N = 25
DIR_UV = [(0.0, 1.0), (0.7071, 0.7071), (1.0, 0.0), (0.7071, -0.7071),
          (0.0, -1.0), (-0.7071, -0.7071), (-1.0, 0.0), (-0.7071, 0.7071)]


def dir_facing(me, them):
    du = them[0] - me[0]
    dv = FN.uv(them)[1] - FN.uv(me)[1]
    L = (du * du + dv * dv) ** 0.5
    if L < 1e-6:
        return 8, 0.0
    du, dv = du / L, dv / L
    best, bv = 8, -9e9
    for d, (bu, bvv) in enumerate(DIR_UV):
        dot = du * bu + dv * bvv
        if dot > bv:
            bv, best = dot, d
    return best, bv


act = NN.ActClient()
try:
    P.set_switch(P.SW_INF_FIRE, False)   # ★ 必须关掉，否则 CD 不存在
    P.set_switch(P.SW_ENEMY_ATK, False)
    P.set_switch(P.SW_NO_REGEN, True)
except Exception as e:
    print("switch err", e)
time.sleep(0.5)

P.summon_enemy()
time.sleep(1.2)

st = PM.read()
print("self=%s opp=%s dist=%s" % (st.get("self"), st.get("opp"), st.get("dist")))

hits = []
prev = HT.read_pair()
for k in range(N):
    st = PM.read()
    me, them = st.get("self"), st.get("opp")
    if me and them:
        d, dot = dir_facing(me, them)
        if d != 8:
            try:
                H.press(act, d)
            except Exception:
                pass
    H.press(act, 12)                        # act1 12 = skill3
    time.sleep(GAP)
    cur = HT.read_pair()
    dmg = 0.0
    try:
        dmg = max(0.0, (prev[1] or 0) - (cur[1] or 0))
    except Exception:
        pass
    prev = cur
    hits.append(dmg)
    print("  #%02d t=%.2f dmg=%.4f" % (k, k * GAP, dmg))

nz = [i for i, d in enumerate(hits) if d > 0.001]
print("\n命中 %d/%d" % (len(nz), N))
print("命中时刻 %s" % [round(i * GAP, 2) for i in nz])
if len(nz) >= 2:
    print("相邻命中间隔 %s" % [round((nz[i + 1] - nz[i]) * GAP, 2) for i in range(len(nz) - 1)])
act.close()
