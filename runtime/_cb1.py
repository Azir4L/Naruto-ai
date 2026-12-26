"""16连的三种摇杆策略对「伤害」与「自机位移」的影响。

动机：tfpos2 里 41% 帧 dist<0.05、97% 帧 |x|>6.5（贴墙），而 ep0 的
t=11 x=1.254 → t=12 x=7.670 是**一帧内跳 6.4 身位**。16连耗时
(COMBO_N-1)*0.20 = 3.0 s，`COMBO_HOLD_DIR` 在这 3 秒里一直按着方向键，
3.0 s × ~2 身位/s ≈ 6.0 —— 正好对上。所以「拉摇杆取消软后摇」实际是
**把角色推到墙上**，此后整局都在墙边按方向键。

A=全程按住（当前实现）
B=只按前 2 拍（0.4 s）锁住朝向，然后松杆再连按
C=完全不按
"""
import sys, io, time, math
sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding="utf-8", errors="replace")
import relaunch as R, panel as P, pos_live as PL, nrtnet, nrt_stick, htable as HT

act = nrtnet.ActClient()
nrt_stick.ensure(act, force=True)
SQ2 = 1.4142135623730951
GAP = 0.20
N = 16


def gd(a, b):
    return math.hypot(b[0] - a[0], (b[1] + b[2] - a[1] - a[2]) / SQ2)


def face(me, them):
    du = them[0] - me[0]
    dv = (them[1] + them[2] - me[1] - me[2]) / SQ2
    best, bd = 8, -9
    for i, (x, y) in enumerate([(0, 1), (.85, .45), (1, 0), (.88, -.47),
                                (0, -1), (-.88, -.47), (-1, 0), (-.85, .45)]):
        s = x * du + y * dv
        if s > bd:
            bd, best = s, i
    return best, bd


def setup():
    R.tap(*P.HUD_RESET); time.sleep(2.4)
    for _ in range(14):
        me = PL.read()["self"]
        if abs(me[0]) < 2.0:
            break
        nrt_stick.move_dir(act, 2 if me[0] < 0 else 6, hold=0.5, settle=0.3)
    P.summon_enemy(); time.sleep(0.9)


def run_one(mode):
    setup()
    st = PL.read()
    me, op = st["self"], st["opp"]
    d, dot = face(me, op)
    x0 = me[0]; h0 = HT.read_pair()
    if d != 8:
        act.send("act1 %d" % d)
        time.sleep(0.20)
    for k in range(N - 1):
        if mode == "B" and k == 2:
            act.send("act1 8")
        time.sleep(GAP)
        act.send("act1 9")
    act.send("act1 8")
    time.sleep(0.9)
    r = PL.read()
    h1 = HT.read_pair()
    dmg = max(0.0, (h0[1] or 0) - (h1[1] or 0))
    return dict(mode=mode, dx=r["self"][0] - x0, dmg=dmg, dot=dot,
                d0=st["dist"], d1=r["dist"])


res = []
for rep in range(4):
    for m in ("A", "B", "C"):
        try:
            res.append(run_one(m))
        except Exception as e:
            print("ERR", m, e)
        time.sleep(0.5)
for m in ("A", "B", "C"):
    g = [r for r in res if r["mode"] == m]
    if not g:
        continue
    dx = [abs(r["dx"]) for r in g]
    dm = [r["dmg"] for r in g]
    print("%s n=%d  伤害 均%.4f %s  |dx| 均%.2f max%.2f  末距 %s" % (
        m, len(g), sum(dm) / len(dm), ["%.3f" % v for v in dm],
        sum(dx) / len(dx), max(dx), ["%.2f" % r["d1"] for r in g]))
act.close()
