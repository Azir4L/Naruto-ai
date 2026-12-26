# -*- coding: utf-8 -*-
"""single-duel 实战可行性探针：点出战 -> 等开打 -> 测三件事
  1) htable.tables() 能不能在实战里找到 fighter table（血量真值）
  2) HealthBar 类实例里能不能读出 (cur,max)
  3) 我方坐标 pos_live / KHPlayerActor 实例里有没有位置
"""
import io, json, os, struct, sys, time
import relaunch as R
import nrtread as NR
import nrt_state as S
import htable as HT
import semantic as SEM
import pos_live as PM

OUT = os.path.join(HERE if (HERE := os.path.dirname(os.path.abspath(__file__))) else ".", "..", ".cap", "duel_probe.json")

def log(*a):
    print(*a, flush=True)

def in_battle():
    """快速判战斗：HealthBar 实例数 >=2 且其中一个 max 形如 3105960"""
    try:
        kl, insts = SEM.klass_of("HealthBar", top=3, limit=40, timeout=60)
    except Exception:
        return False, []
    return len(insts) >= 2, insts

def main():
    p = int(R.pid())
    log("pid", p, "focus", R.focus())
    # 1) 点出战
    R.tap(2043, 1184, wait=1.0)
    log("tapped 出战, waiting for battle...")
    t0 = time.time()
    insts = []
    while time.time() - t0 < 150:
        ok, insts = in_battle()
        if ok:
            log("battle detected after %.1fs, HealthBar n=%d" % (time.time() - t0, len(insts)))
            break
        time.sleep(4.0)
    else:
        log("battle NOT detected in 150s; HealthBar n=%d" % len(insts))
        return
    time.sleep(2.0)
    res = {"pid": p, "t": time.time(), "hb": [], "tables": [], "pos": None}
    rd = NR.open_reader()
    # 2) 逐个 HealthBar 实例 dump int32
    for a in insts[:8]:
        try:
            buf = rd.block_bin(a, 0x120)
        except Exception as e:
            res["hb"].append({"obj": hex(a), "err": repr(e)})
            continue
        n = len(buf) // 4
        v = struct.unpack_from("<%di" % n, buf, 0)
        fx = struct.unpack_from("<%df" % n, buf, 0)
        cand = []
        for i in range(n - 4):
            if 0 < v[i] <= v[i + 2] and 1000 <= v[i + 2] <= 20000000:
                cand.append({"off": i * 4, "cur": v[i], "max": v[i + 2]})
        res["hb"].append({"obj": hex(a), "int0_8": list(v[:8]),
                          "float0_8": [round(x, 3) for x in fx[:8]],
                          "pairs": cand[:8]})
    # 3) htable
    try:
        res["tables"] = [{"base": hex(b), "cur": c, "max": m} for b, c, m in HT.tables(rd, p)]
    except Exception as e:
        res["tables"] = [{"err": repr(e)}]
    # 4) pos
    try:
        q = PM.read()
        res["pos"] = {"pos_ok": q.get("pos_ok"), "pos_why": q.get("pos_why"),
                      "self": q.get("self"), "opp": q.get("opp"), "dist": q.get("dist")}
    except Exception as e:
        res["pos"] = {"err": repr(e)}
    # 5) KHPlayerActor 实例里的坐标
    try:
        kl, kp = SEM.klass_of("KHPlayerActor", top=3, limit=20, timeout=60)
        hits = []
        for a in kp[:20]:
            for addr, xyz in SEM.struct_scan(rd, a)[:3]:
                hits.append({"obj": hex(a), "at": hex(addr),
                             "xyz": [round(t, 3) for t in xyz]})
        res["kpa"] = {"klass": hex(kl), "n": len(kp), "pos": hits[:12]}
    except Exception as e:
        res["kpa"] = {"err": repr(e)}
    io.open(OUT, "w", encoding="utf-8").write(json.dumps(res, ensure_ascii=False, indent=1))
    log(json.dumps(res, ensure_ascii=False, indent=1)[:3000])

main()
