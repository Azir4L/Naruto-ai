# -*- coding: utf-8 -*-
"""duel_run.py —— 单挑决斗场一次完整探针（后台跑，不逐轮往返）

纪律（防止把活进程扫崩，见 docs/CRASH_ROOTCAUSE.md）：
  * 等待开打期间**不扫内存**，只用 nrtclass 枚举 HealthBar（2 s，读的是类型表）
  * 进战斗后 `htable.tables()` **最多 3 次**，间隔 >= 20 s
  * 拿到表之后只读 4 个 int32
"""
import io, json, os, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import relaunch as R
import nrtread as NR
import duel as D
import semantic as SEM
import pos_live as PM

LOG = os.path.join(HERE, "..", ".cap", "duel_run.log")
OUT = os.path.join(HERE, "..", ".cap", "duel_run.json")

def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(s + "\n")

def hb_count():
    try:
        kl, insts = SEM.klass_of("HealthBar", top=3, limit=60, timeout=60)
        return len(insts), insts
    except Exception as e:
        return -1, [repr(e)]

def main():
    io.open(LOG, "w", encoding="utf-8").write("")
    log("=== duel_run start", time.strftime("%H:%M:%S"))
    ok, msg = D.ensure_daemons()
    log("daemons", ok, msg)
    if not ok:
        return
    p = int(R.pid()); log("pid", p)

    # --- 1) 点出战 ---
    log("tap 出战 (2043,1184)")
    R.tap(2043, 1184, wait=2.0)

    # --- 2) 等开打：类名轮询（不扫内存） ---
    t0 = time.time()
    n_hb, insts = hb_count()
    log("lobby HealthBar n=%d" % n_hb)
    while time.time() - t0 < 120:
        time.sleep(6.0)
        n, ins = hb_count()
        log("  t=%4.1fs HealthBar n=%d" % (time.time() - t0, n))
        if n > n_hb and n >= 2:
            break
    log("wait done after %.1fs" % (time.time() - t0))

    # --- 3) 进战斗后最多 3 次全内存扫描 ---
    tb = []
    for k in range(3):
        try:
            rd = D.reader()
            t1 = time.time()
            tb = __import__("htable").tables(rd, p)
            log("scan #%d %.1fs tables=%d %s" % (k + 1, time.time() - t1, len(tb),
                                                 [(hex(b), c, m) for b, c, m in tb[:4]]))
        except Exception as e:
            log("scan #%d ERR %r" % (k + 1, e)); tb = []
        if len(tb) >= 2:
            break
        if time.time() - t0 > 200:
            break
        time.sleep(20.0)
    if len(tb) < 2:
        log("NO TABLES — 未进战斗或地址不对")
        return
    tb = tb[:2]
    c = D.load_cache(); c["tables"] = [{"base": hex(b), "cur": cur, "max": m} for b, cur, m in tb]
    D.save_cache(c)

    # --- 4) 判侧别 ---
    res = {"pid": p, "tables": [(hex(b), cur, m) for b, cur, m in tb]}
    try:
        from nrtnet import ActClient
        act = ActClient()
    except Exception as e:
        log("ActClient ERR %r" % e); act = None
    sd = D.decide_side(tb, act)
    if sd is None:
        log("主动探针未分出，试被动法（挨打 3 s）")
        for _ in range(3):
            sd = D.side_from_damage(tb)
            if sd:
                break
    log("side =", sd)
    res["side"] = sd
    res["state"] = D.read_state(tb)
    log("state", res["state"])

    # --- 5) 坐标尝试 ---
    coord = {}
    try:
        kl, kp = SEM.klass_of("KHPlayerActor", top=3, limit=24, timeout=60)
        rd = D.reader()
        hits = []
        for a in kp[:24]:
            for addr, xyz in SEM.struct_scan(rd, a)[:2]:
                hits.append({"obj": hex(a), "at": hex(addr),
                             "xyz": [round(t, 3) for t in xyz]})
        coord["kpa"] = {"klass": hex(kl), "n": len(kp), "hits": hits[:16]}
    except Exception as e:
        coord["kpa"] = {"err": repr(e)}
    try:
        q = PM.read()
        coord["pos_live"] = {"ok": q.get("pos_ok"), "why": q.get("pos_why"),
                             "self": q.get("self"), "dist": q.get("dist")}
    except Exception as e:
        coord["pos_live"] = {"err": repr(e)}
    res["coord"] = coord
    log("kpa", json.dumps(coord.get("kpa", {}), ensure_ascii=False)[:1200])
    log("pos_live", json.dumps(coord.get("pos_live", {}), ensure_ascii=False)[:400])

    # --- 6) 连续读 8 秒血量，看是否在动 ---
    series = []
    t2 = time.time()
    while time.time() - t2 < 8.0:
        s = D.read_state(tb)
        if s:
            series.append({"t": round(s["t"] - t2, 2), "raw": s["raw"],
                           "self": s["hp_self"], "opp": s["hp_opp"]})
        time.sleep(0.5)
    res["series"] = series
    log("series n=%d" % len(series))
    if series:
        log("  first", json.dumps(series[0]))
        log("  last ", json.dumps(series[-1]))
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    log("=== DONE")

main()
