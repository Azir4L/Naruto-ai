# -*- coding: utf-8 -*-
"""duel_go2.py —— 进单挑决斗场实战（修正版）

上一版 duel_go.py 的致命 bug（已修）：
  判定器只要求「任一条血条是红的」→ 阵容页的红色立绘就让 opp=0.852 满足条件
  → 整个导航一步没执行，后续 62 秒全量扫描是在阵容页上空转。
  正确判据：**两条血条必须同时是红的**（战斗里 self/opp 都是满格长条；
  阵容页 self=0.000，会被 AND 排除）。

导航按「三种起点都安全」的顺序尝试：
  A) 已在战斗 → 直接采样
  B) 在阵容页 → 点 出战 (2046,1186)
  C) 在训练场 → 暂停(2480,50) → 退出战斗(1000,910) → 单挑对决(453,533)
     → 匹配(2280,1115) → 出战(2046,1186)
"""
import io, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import relaunch as R
import hp_bar as HB
import duel as D

CAP = os.path.join(HERE, "..", ".cap")
LOG = os.path.join(CAP, "duel_go2.log")
SHOT = os.path.join(CAP, "duel_go2")

def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(s + "\n")

def bars():
    im = R.grab()
    try:
        return HB.red_ratio(im, *HB.SELF_X), HB.red_ratio(im, *HB.OPP_X)
    except Exception as e:
        log("bars ERR", repr(e)); return 0.0, 0.0

def in_battle():
    a, b = bars()
    return (a > 0.55 and b > 0.55), a, b

def snap(tag):
    try:
        R.shot("duel_go2_" + tag)
    except Exception as e:
        log("snap ERR", repr(e))

def wait_battle(secs):
    t0 = time.time()
    while time.time() - t0 < secs:
        time.sleep(2.5)
        ok, a, b = in_battle()
        if int(time.time() - t0) % 10 < 3:
            log("   wait %.0fs self=%.2f opp=%.2f" % (time.time() - t0, a, b))
        if ok:
            log("BATTLE at %.0fs self=%.2f opp=%.2f" % (time.time() - t0, a, b))
            return True
    return False

def main():
    io.open(LOG, "w", encoding="utf-8").write("")
    log("=== duel_go2", time.strftime("%H:%M:%S"), "pid", R.pid())
    ok, msg = D.ensure_daemons(); log("daemons", ok, msg)
    if not ok:
        return
    ok, a, b = in_battle(); log("initial self=%.3f opp=%.3f in_battle=%s" % (a, b, ok))
    if not ok:
        log("[B] 试阵容页出战"); R.tap(2046, 1186, wait=2.0)
        if not wait_battle(25):
            log("[C] 走训练场退出链")
            R.tap(2480, 50, wait=2.0); R.tap(1000, 910, wait=4.0)
            R.tap(453, 533, wait=5.0); snap("c1")
            R.tap(2280, 1115, wait=9.0); snap("c2")
            R.tap(2046, 1186, wait=3.0); snap("c3")
            if not wait_battle(180):
                log("NO BATTLE — abort"); snap("fail"); return
    else:
        log("已在战斗")

    tb = []
    for k in range(2):
        try:
            rd = D.reader()
            t1 = time.time()
            tb = __import__("htable").tables(rd, int(R.pid()))
            dt = time.time() - t1
            log("SCAN #%d %.1fs tables=%d %s" % (k + 1, dt, len(tb),
                                                 [(hex(x), c) for x, c, _ in tb[:4]]))
        except Exception as e:
            log("SCAN #%d ERR %r" % (k + 1, e)); tb = []
        if len(tb) >= 2:
            break
        time.sleep(12.0)
    if len(tb) < 2:
        log("NO TABLES"); snap("notb")
        a, b = bars(); log("bars at fail self=%.2f opp=%.2f" % (a, b))
        return
    tb = tb[:2]
    c = D.load_cache()
    c["tables"] = [{"base": hex(x), "cur": cur, "max": m} for x, cur, m in tb]
    c["scans"] = {"n": 1, "t": time.time()}
    c["side"] = None
    D.save_cache(c)
    log("tables saved")

    act = None
    try:
        from nrtnet import ActClient
        act = ActClient(); log("ActClient ok")
    except Exception as e:
        log("ActClient ERR", repr(e))
    sd = D.decide_side(tb, act)
    if sd is None:
        log("主动未分出，被动法")
        for _ in range(4):
            sd = D.side_from_damage(tb)
            if sd: break
    log("SIDE =", sd)

    ser = []
    t2 = time.time()
    while time.time() - t2 < 20:
        s = D.read_state(tb)
        if s:
            ser.append([round(s["t"] - t2, 1), s["raw"], s["hp_self"], s["hp_opp"]])
        time.sleep(0.4)
    ch = sum(1 for i in range(1, len(ser)) if ser[i][1] != ser[i-1][1])
    log("series n=%d changes=%d" % (len(ser), ch))
    if ser:
        log("  first", ser[0]); log("  last ", ser[-1])
    io.open(os.path.join(CAP, "duel_go2.json"), "w", encoding="utf-8").write(
        json.dumps({"side": sd, "tables": [(hex(x), cur, m) for x, cur, m in tb],
                    "n": len(ser), "changes": ch, "series": ser},
                   ensure_ascii=False, indent=1))
    log("=== DONE")

main()
