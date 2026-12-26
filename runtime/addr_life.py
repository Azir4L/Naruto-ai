#!/usr/bin/env python
"""地址寿命实测：短按复位 / 长按复位 / 重登 之后，各传感器的裸地址还能不能用。

目的：回答「每次新开一局都要重建吗」，并给出「哪些必须重建、哪些不用」的事实。
不改任何模型文件，只读。
"""
import os
import sys
import json
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R

MODELS = os.path.join(HERE, "..", "models")
SQ2 = 2 ** 0.5


def _j(name):
    p = os.path.join(MODELS, name)
    try:
        with open(p, encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return tuple(round(x, 3) for x in v)


def grd(a, b):
    dx = a[0] - b[0]
    dh = ((a[1] - b[1]) + (a[2] - b[2])) / SQ2
    return (dx * dx + dh * dh) ** 0.5


def snap(tag):
    """读一遍全部传感器，返回 dict。"""
    rd = nrtread.open_reader()
    out = {"tag": tag, "pid": rd.pid()}
    pf = _j("pos_field.json")
    hs = _j("hp_side.json")
    of = _j("orb_field.json")
    # 坐标
    for key, name in (("self_cur", "self"), ("opp_cur", "opp")):
        a = pf.get(key)
        if not a:
            out[name] = None
            continue
        a = int(a, 16) if isinstance(a, str) else int(a)
        try:
            out[name] = r3(rd, a)
        except Exception as e:
            out[name] = "ERR:%s" % e
    if isinstance(out.get("self"), tuple) and isinstance(out.get("opp"), tuple):
        out["dist"] = round(grd(out["self"], out["opp"]), 3)
    # 血量表
    for key, name in (("self", "hp_self"), ("opp", "hp_opp")):
        b = hs.get(key)
        if not b:
            out[name] = None
            continue
        b = int(b, 16) if isinstance(b, str) else int(b)
        try:
            v = rd.read_i32([b + 0x18, b + 0x20])
            out[name] = (v[0], v[1], round(v[0] / v[1], 4) if v[1] else None)
        except Exception as e:
            out[name] = "ERR:%s" % e
    # 奥义点
    oa = of.get("addr")
    if oa:
        oa = int(oa, 16) if isinstance(oa, str) else int(oa)
        try:
            raw = rd.read_i32([oa])[0]
            out["orb_raw"] = raw
            out["orbs"] = raw - 5
        except Exception as e:
            out["orb_raw"] = "ERR:%s" % e
    return out


def show(s):
    print("  [%s] pid=%s" % (s["tag"], s["pid"]))
    for k in ("self", "opp", "dist", "hp_self", "hp_opp", "orb_raw", "orbs"):
        if k in s:
            print("      %-8s %s" % (k, s[k]))


def main():
    print("[1] 基线")
    a = snap("base")
    show(a)

    print("\n[2] 短按复位（tap 1024,88）")
    R.tap(1024, 88, wait=1.6)
    time.sleep(2.0)
    b = snap("short_reset")
    show(b)

    print("\n[3] 再次短按复位（确认稳定）")
    R.tap(1024, 88, wait=1.6)
    time.sleep(2.0)
    c = snap("short_reset2")
    show(c)

    print("\n=== 判定 ===")
    for key in ("self", "opp", "hp_self", "hp_opp", "orb_raw"):
        va, vb, vc = a.get(key), b.get(key), c.get(key)
        if not isinstance(va, tuple):
            continue
        same1 = (va == vb)
        same2 = (vb == vc)
        print("  %-8s 基线=%s  复位1后=%s  复位2后=%s   → %s"
              % (key, va, vb, vc,
                 "存活" if (same1 and same2) else ("变了" if not same1 else "复位2后变")))

    out = os.path.join(MODELS, "addr_lifetime.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump({"t": time.time(), "base": a, "short1": b, "short2": c},
                  f, ensure_ascii=False, indent=1)
    print("\n已写 %s" % out)


if __name__ == "__main__":
    main()
