# -*- coding: utf-8 -*-
r"""按 **类名 + 字段名** 直读双方血量 —— 取代「全内存扫 3105960 + 结构指纹」。

## 背景（老路子的问题）

`htable.tables()` 用 `--exact 3105960` 扫全部 rw 段（约 2.5 GB，4~62 s），
再用结构指纹 `{0x0F8:124238, 0x100:256, 0x198:1, 0x1B8:65792}` 从 30 个副本里筛真表。
- 训练场可接受
- **实战里扫 62 s 一张表都没找到**（`docs/DUEL_FEASIBILITY.md`）
- 每次崩溃恢复都要重扫

## 新路子（本模块）

`HealthBar` 是 MonoBehaviour，`semantic.klass_of("HealthBar")` 走类型表（约 2 s，不扫内存），
拿到全部实例地址，然后直读已知字段：

    HealthBar
      +0x0018  curHP     int32     当前血量（满血 3105960）
      +0x0020  totalHP   int32     最大血量
      +0x00d8  nPreCurHp
      +0x00e8  nShowCurHP
      +0x0148  mCurBlackHp

两个实例 = 我方 + 对手。**判敌我**仍靠 `htable.probe()` 的技能探针（打一发看哪个掉血），
但地址来源从「62 s 全内存扫」变成「2 s 读类型表」。

## 用法

    import hp_class
    print(hp_class.read())          # {'ok':True,'self':..,'opp':..,'raw':[(addr,cur,total),..]}
    hp_class.calibrate(act)         # 技能探针判敌我，写 models/hp_class.json
    hp_class.cur()                  # (self_ratio, opp_ratio) 快速读
"""
import json
import os
import struct
import time

import nrtread as NR
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
CACHE = os.path.join(HERE, "..", "models", "hp_class.json")

HP_FULL = 3105960
OFF_CUR = 0x18
OFF_TOTAL = 0x20
OFF_PRECUR = 0xD8
OFF_SHOWCUR = 0xE8
OFF_BLACK = 0x148

_RD = None
_SHOTS = None


def reader(retry=3):
    global _RD
    p = int(R.pid())
    for _ in range(retry):
        try:
            if _RD is None:
                _RD = NR.open_reader()
            if int(_RD.pid()) != p:
                _RD.set_pid(p)
            _SHOTS = None
            return _RD
        except Exception:
            try:
                NR.reset_reader()
            except Exception:
                pass
            _RD = None
            time.sleep(0.4)
    raise RuntimeError("nrtread 连不上")


def shots(force=False):
    """HealthBar 的全部实例地址（读类型表，约 2 s）。"""
    global _SHOTS
    if _SHOTS and not force:
        return _SHOTS
    import semantic as SEM
    kl, insts = SEM.klass_of("HealthBar", top=1, limit=12)
    _SHOTS = list(insts or [])
    return _SHOTS


def read_raw():
    """返回 [(addr, cur, total)]，不判敌我。"""
    rd = reader()
    out = []
    for a in shots():
        try:
            b = rd.block_bin(a, 0x28)
        except Exception:
            continue
        if not b or len(b) < 0x28:
            continue
        cur = struct.unpack_from("<i", b, OFF_CUR)[0]
        tot = struct.unpack_from("<i", b, OFF_TOTAL)[0]
        if tot <= 0:
            continue
        out.append((a, cur, tot))
    return out


def load_cache():
    if not os.path.exists(CACHE):
        return None
    try:
        with open(CACHE, "r", encoding="utf-8") as f:
            d = json.load(f)
    except Exception:
        return None
    if d.get("pid") != int(R.pid()):
        return None
    return d


def save_cache(d):
    d = dict(d)
    d["pid"] = int(R.pid())
    d["t"] = time.time()
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    return d


def read():
    """返回 {'ok','self','opp','raw','why'}，self/opp 是 dict(cur,total,ratio,addr)。"""
    rows = read_raw()
    if len(rows) < 2:
        return {"ok": False, "self": None, "opp": None, "raw": rows,
                "why": "HealthBar 实例只有 %d 个" % len(rows)}
    c = load_cache()
    if c and c.get("self") and c.get("opp"):
        by = {a: (cur, tot) for a, cur, tot in rows}
        s = by.get(int(str(c["self"]), 0) if isinstance(c["self"], str) else c["self"])
        o = by.get(int(str(c["opp"]), 0) if isinstance(c["opp"], str) else c["opp"])
        if s and o:
            return {"ok": True, "raw": rows, "why": "cache",
                    "self": {"addr": c["self"], "cur": s[0], "total": s[1],
                             "ratio": s[0] / s[1] if s[1] else 0.0},
                    "opp": {"addr": c["opp"], "cur": o[0], "total": o[1],
                            "ratio": o[0] / o[1] if o[1] else 0.0}}
    # 没有缓存：按地址排序取前两个（顺序不可靠，必须标 why）
    rows.sort(key=lambda x: x[0])
    a1, c1, t1 = rows[0]
    a2, c2, t2 = rows[1]
    return {"ok": True, "raw": rows, "why": "未标定（顺序不可信）",
            "self": {"addr": a1, "cur": c1, "total": t1,
                     "ratio": c1 / t1 if t1 else 0.0},
            "opp": {"addr": a2, "cur": c2, "total": t2,
                    "ratio": c2 / t2 if t2 else 0.0}}


def cur():
    st = read()
    if not st["ok"]:
        return None, None
    return st["self"]["ratio"], st["opp"]["ratio"]


def calibrate(act=None, tries=3, settle=2.2, skill_idx=10):
    """技能探针：打一发，看哪一路 curHP 下降 → 那是我方打的对手。"""
    import nrt_hold as H
    rd = reader()
    rows0 = read_raw()
    if len(rows0) < 2:
        raise RuntimeError("HealthBar 实例不足（%d）" % len(rows0))
    print("[calibrate] 初始: %s" % [(hex(a), c, t) for a, c, t in rows0])
    base = {a: c for a, c, t in rows0}
    drops = {}
    own = None
    for k in range(tries):
        try:
            H.press(act, skill_idx) if act is not None else None
        except Exception as e:
            print("  下发失败 %s" % e)
        time.sleep(settle)
        rows = read_raw()
        for a, c, t in rows:
            b0 = base.get(a)
            if b0 is None:
                continue
            if b0 - c > 3000:
                drops[a] = drops.get(a, 0) + (b0 - c)
        print("  try%d 掉血累计 %s" % (k, {hex(a): int(v) for a, v in drops.items()}))
        if drops:
            break
    if not drops:
        raise RuntimeError("技能探针没有掉血，无法判敌我")
    opp = max(drops.items(), key=lambda kv: kv[1])[0]
    others = [a for a, c, t in rows0 if a != opp]
    if not others:
        raise RuntimeError("只找到 1 个实例")
    own = others[0]
    d = save_cache({"self": own, "opp": opp,
                    "how": "技能探针 idx=%d 掉血 %d" % (skill_idx, int(drops[opp]))})
    print("[calibrate] self=%#x opp=%#x → %s" % (own, opp, os.path.basename(CACHE)))
    return d


if __name__ == "__main__":
    import sys
    if "--cal" in sys.argv:
        import nrtnet
        c = nrtnet.ActClient()
        try:
            calibrate(c)
        finally:
            try:
                c.close()
            except Exception:
                pass
    else:
        st = read()
        print("pid %d  ok=%s  why=%s" % (int(R.pid()), st["ok"], st["why"]))
        for a, c, t in st["raw"]:
            print("   %#x  cur=%d total=%d ratio=%.4f" % (a, c, t, c / t if t else 0))
        if st["ok"]:
            print("  self %.4f  opp %.4f" % (st["self"]["ratio"], st["opp"]["ratio"]))
