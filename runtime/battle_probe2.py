# -*- coding: utf-8 -*-
"""单挑决斗场实战探针 v2：点出战 -> 用 fighter table 指纹判开打 -> 立刻三项采样"""
import io, json, os, struct, time
import relaunch as R
import nrtread as NR
import htable as HT
import semantic as SEM

LOG = os.path.join("..", ".cap", "duel2.log")
def log(*a):
    s = " ".join(str(x) for x in a)
    print(s, flush=True)
    with io.open(LOG, "a", encoding="utf-8") as f:
        f.write(s + "\n")

def reader():
    for i in range(4):
        try:
            return NR.open_reader()
        except Exception as e:
            log("reader retry %d: %r" % (i, e))
            try: NR.reset_reader()
            except Exception: pass
            time.sleep(1.5)
    return None

def main():
    io.open(LOG, "w", encoding="utf-8").write("")
    p = int(R.pid()); log("pid", p, "focus", R.focus())
    rd = reader()
    if rd is None:
        log("NO READER"); return
    log("reader ok pid", rd.pid())
    # 先看当前是否已在战斗
    t0 = time.time()
    try:
        tb = HT.tables(rd, p)
    except Exception as e:
        log("tables ERR %r" % (e,)); tb = []
    log("pre-battle tables=%d (%.1fs)" % (len(tb), time.time()-t0))
    if len(tb) < 2:
        log("tap 出战 (2043,1184)")
        R.tap(2043, 1184, wait=2.0)
        t0 = time.time()
        got = False
        while time.time() - t0 < 180:
            time.sleep(3.0)
            try:
                tb = HT.tables(rd, p)
            except Exception as e:
                log("tables ERR %r" % (e,)); tb = []
            if len(tb) >= 2:
                got = True
                log("BATTLE detected after %.1fs tables=%d" % (time.time()-t0, len(tb)))
                break
            if int(time.time()-t0) % 15 < 3:
                log("  waiting %.0fs tables=%d" % (time.time()-t0, len(tb)))
        if not got:
            log("battle NOT detected"); return
    # 立刻采样
    res = {"pid": p, "tables": [{"base": hex(b), "cur": c, "max": m} for b, c, m in tb[:6]]}
    log("tables", json.dumps(res["tables"]))
    # HealthBar 实例
    t0 = time.time()
    try:
        kl, insts = SEM.klass_of("HealthBar", top=3, limit=40, timeout=60)
        log("HealthBar klass=%#x n=%d (%.1fs)" % (kl, len(insts), time.time()-t0))
        hb = []
        for a in insts[:10]:
            try:
                buf = rd.block_bin(a, 0x200)
            except Exception as e:
                hb.append({"obj": hex(a), "err": repr(e)}); continue
            n = len(buf)//4
            v = struct.unpack_from("<%di" % n, buf, 0)
            pairs = []
            for i in range(n-8):
                if 0 < v[i] <= 3105960 and v[i+8] == 3105960:
                    pairs.append({"off": i*4, "cur": v[i], "ratio": round(v[i]/3105960.0, 4)})
            hb.append({"obj": hex(a), "pairs": pairs[:4]})
        res["hb"] = hb
        log("hb", json.dumps(hb, ensure_ascii=False)[:1200])
    except Exception as e:
        log("hb ERR %r" % (e,))
    # 打一发看血量变化（验证真值源）
    try:
        before = [(c, m) for _, c, m in tb[:2]]
        R.tap(2064, 1264, wait=1.2)   # skill1
        time.sleep(1.6)
        tb2 = HT.tables(rd, p)
        after = [(c, m) for _, c, m in tb2[:2]]
        res["probe_hit"] = {"before": before, "after": after}
        log("probe_hit", json.dumps(res["probe_hit"]))
    except Exception as e:
        log("probe ERR %r" % (e,))
    io.open(os.path.join("..", ".cap", "duel2.json"), "w", encoding="utf-8").write(
        json.dumps(res, ensure_ascii=False, indent=1))
    log("DONE")

main()
