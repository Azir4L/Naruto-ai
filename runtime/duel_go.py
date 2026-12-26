# -*- coding: utf-8 -*-
"""duel_go.py —— 决斗场主页 → 单挑对决 → 匹配 → 出战 → 战斗内一次性探针

纪律（见 docs/CRASH_ROOTCAUSE.md）：
  * 等开打期间不扫内存，只用截图判「两条血条亮起来」
  * 进战斗后 htable.tables() 最多 2 次，之后只读 4 个 int32
"""
import io, json, os, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import relaunch as R
import hp_bar as HB
import duel as D

CAP = os.path.join(HERE, "..", ".cap")
LOG = os.path.join(CAP, "duel_go.log")

def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(s + "\n")

def redboth():
    im = R.grab()
    return HB.red_ratio(im, *HB.SELF_X), HB.red_ratio(im, *HB.OPP_X)

def shot(tag):
    try:
        R.shot(tag)
        return tag
    except Exception as e:
        log("shot ERR", repr(e)); return ""

def main():
    io.open(LOG, "w", encoding="utf-8").write("")
    log("=== duel_go", time.strftime("%H:%M:%S"), "pid", R.pid())
    ok, msg = D.ensure_daemons(); log("daemons", ok, msg)

    a, b = redboth(); log("red self=%.3f opp=%.3f" % (a, b))
    if not (a > 0.55 or b > 0.55):
        log("不在战斗，开始导航")
        shot("go0")
        log("tap banner (320,480)"); R.tap(320, 480, wait=4.0); shot("go1")
        log("tap match (2280,1115)"); R.tap(2280, 1115, wait=7.0); shot("go2")
        log("tap 出战 (2043,1184)"); R.tap(2043, 1184, wait=3.0); shot("go3")

    # 等开打
    t0 = time.time()
    got = False
    while time.time() - t0 < 200:
        time.sleep(3.0)
        try:
            a, b = redboth()
        except Exception as e:
            log("grab ERR", repr(e)); continue
        if int(time.time() - t0) % 15 < 4:
            log("  t=%3.0fs red self=%.2f opp=%.2f" % (time.time() - t0, a, b))
        if a > 0.55 or b > 0.55:
            got = True
            log("BATTLE after %.0fs  red self=%.2f opp=%.2f" % (time.time() - t0, a, b))
            break
    if not got:
        log("NO BATTLE in 200s"); shot("go_fail"); return

    # 战斗内：一次扫描
    tb = []
    for k in range(2):
        try:
            rd = D.reader()
            t1 = time.time()
            tb = __import__("htable").tables(rd, int(R.pid()))
            log("SCAN #%d %.1fs tables=%d %s" % (k + 1, time.time() - t1, len(tb),
                                                 [(hex(x), c) for x, c, _ in tb[:4]]))
        except Exception as e:
            log("SCAN #%d ERR %r" % (k + 1, e)); tb = []
        if len(tb) >= 2:
            break
        time.sleep(15.0)
    if len(tb) < 2:
        log("NO TABLES in battle"); shot("go_notb"); return
    tb = tb[:2]
    c = D.load_cache()
    c["tables"] = [{"base": hex(x), "cur": cur, "max": m} for x, cur, m in tb]
    c["scans"] = {"n": 1, "t": time.time()}
    D.save_cache(c)

    # 判侧别
    act = None
    try:
        from nrtnet import ActClient
        act = ActClient()
        log("ActClient ok")
    except Exception as e:
        log("ActClient ERR", repr(e))
    sd = D.decide_side(tb, act)
    if sd is None:
        log("主动未分出，试被动")
        for _ in range(4):
            sd = D.side_from_damage(tb)
            if sd:
                break
    log("SIDE =", sd)

    # 连读 20 秒
    ser = []
    t2 = time.time()
    while time.time() - t2 < 20:
        s = D.read_state(tb)
        if s:
            ser.append([round(s["t"] - t2, 1), s["raw"], s["hp_self"], s["hp_opp"]])
        time.sleep(0.5)
    log("series n=%d" % len(ser))
    if ser:
        log("  first", ser[0]); log("  last ", ser[-1])
        # 变化统计
        ch = sum(1 for i in range(1, len(ser)) if ser[i][1] != ser[i - 1][1])
        log("  changes", ch, "of", len(ser))
    io.open(os.path.join(CAP, "duel_go.json"), "w", encoding="utf-8").write(
        json.dumps({"side": sd, "tables": [(hex(x), cur, m) for x, cur, m in tb],
                    "series": ser}, ensure_ascii=False, indent=1))
    log("=== DONE")

main()
