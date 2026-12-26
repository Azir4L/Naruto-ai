# -*- coding: utf-8 -*-
"""hb_cal.py —— 在训练场里标定 HealthBar 实例内的血量字段偏移。

思路：训练场已知 htable 给出真值（3105960 满血、结构指纹固定）。
1) 枚举 HealthBar 类实例，dump 每个实例 0x400 字节
2) 找出「值 == htable.cur」和「值 == 3105960」的 int32 成对偏移
3) 打一下对手让血量下降，再 dump，看哪一对跟着掉 → 这就是 (cur, max)
"""
import io, json, os, struct, sys, time
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import relaunch as R
import nrtread as NR
import htable as HT
import semantic as SEM

HP_FULL = 3105960
CAP = os.path.join(HERE, "..", ".cap")
OUT = os.path.join(CAP, "hb_cal.json")

def log(*a):
    print(" ".join(str(x) for x in a), flush=True)

def dump_instances(rd, insts, span=0x400):
    out = []
    for a in insts:
        try:
            buf = rd.block_bin(a, span)
        except Exception as e:
            out.append({"obj": hex(a), "err": repr(e)})
            continue
        n = len(buf) // 4
        vi = struct.unpack_from("<%di" % n, buf, 0)
        vf = struct.unpack_from("<%df" % n, buf, 0)
        out.append({"obj": a,
                    "i32": list(vi),
                    "f32": [round(x, 4) for x in vf]})
    return out

def pairs_of(rec, cur, mx):
    """在一条实例里找 (cur, mx) 相邻 8 字节的偏移"""
    v = rec["i32"]
    hits = []
    for i in range(len(v) - 3):
        if v[i] == mx and 0 <= v[i] == mx:
            pass
    for i in range(len(v) - 4):
        # 形如 [cur, ?, max] 或 [cur, max]
        for gap in (1, 2):
            if i + gap < len(v):
                if v[i] == cur and v[i + gap] == mx:
                    hits.append({"off_cur": i * 4, "off_max": (i + gap) * 4, "gap": gap})
    return hits

def main():
    p = int(R.pid())
    log("pid", p, "focus", R.focus()[:60])
    try:
        NR.reset_reader()
    except Exception:
        pass
    rd = NR.open_reader()
    tb = HT.tables(rd, p)
    log("htable tables=%d" % len(tb), [(hex(b), c, m) for b, c, m in tb])
    if len(tb) < 2:
        log("训练场没找到两张表，先复位一下再试")
        return
    kl, insts = SEM.klass_of("HealthBar", top=3, limit=60, timeout=90)
    log("HealthBar klass=%#x insts=%d" % (kl, len(insts)))
    d0 = dump_instances(rd, insts[:60])
    log("dumped %d instances" % len(d0))

    # 用「所有 htable cur 值」当候选
    curs = list({c for _, c, _ in tb})
    log("htable curs =", curs)
    found = {}
    for rec in d0:
        if "i32" not in rec:
            continue
        for cur in curs:
            for h in pairs_of(rec, cur, HP_FULL):
                k = (h["off_cur"], h["off_max"])
                found.setdefault(k, []).append({"obj": rec["obj"], "cur": cur})
    log("候选偏移对：")
    for k, v in sorted(found.items()):
        log("   off_cur=%#06x off_max=%#06x  n=%d  objs=%s" %
            (k[0], k[1], len(v), [hex(o["obj"]) for o in v[:4]]))

    # 另外看一眼：which offsets equal HP_FULL at all
    log("--- 各实例里 == HP_FULL 的偏移 ---")
    for rec in d0[:12]:
        if "i32" not in rec:
            continue
        offs = [i * 4 for i, x in enumerate(rec["i32"]) if x == HP_FULL]
        log("   %s  n=%d  offs=%s" % (hex(rec["obj"]), len(offs), [hex(o) for o in offs[:10]]))

    io.open(OUT, "w", encoding="utf-8").write(json.dumps(
        {"pid": p, "klass": hex(kl), "tables": [(hex(b), c, m) for b, c, m in tb],
         "cands": [{"off_cur": k[0], "off_max": k[1], "n": len(v),
                    "objs": [o["obj"] for o in v]} for k, v in sorted(found.items())]},
        ensure_ascii=False, indent=1))
    log("saved", OUT)

main()
