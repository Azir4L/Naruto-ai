#!/usr/bin/env python
"""语义定位：用 IL2CPP 类名反查 klass*，再在实例里用「结构指纹」认出我方/敌方。

为什么要有这个脚本
------------------
绝对地址只能活一局：打完一把、退出重进、游戏崩溃，地址全废，原先要靠 90 s 撞墙
搜索重建。`nrtclass` 给了更稳的路子 —— 引擎里的类型名是明文（不然反射/序列化全废），
所以「类名 → klass* → 实例清单」在任何一局都成立，只有地址变。

用法
----
    py semantic.py --probe                  # 每次开局跑这个，重建全部地址
    py semantic.py --probe --roles          # 额外用血量表反推 self/opp
    py semantic.py --show                   # 只读缓存，看还活不活

落盘 models/semantic.json：
    pid / klass / insts / self / opp / hp_self / hp_opp / t
"""
import os
import sys
import json
import time
import struct
import argparse
import subprocess

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread
import relaunch as R

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "semantic.json")
ADB = os.environ.get("NRT_ADB", "D:/leidian/LDPlayer14/adb.exe")
TMP = "/data/local/tmp/nrtclass"
HP_FULL = 3105960
SQ2 = 2 ** 0.5
# 已在本版本确认存在的类名（引擎类型名，明文）
CLASSES = ["KHPlayerActor", "KHActor", "HealthBar"]


# ---------------------------------------------------------------- 工具

def sh(cmd, timeout=120):
    """在设备上以 root 跑一条命令，返回 stdout。"""
    p = subprocess.run([ADB, "shell", "su -c '%s'" % cmd.replace("'", "'\\''")],
                       capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=timeout)
    return (p.stdout or "") + (p.stderr or "")


def pid():
    return int(R.pid())


def klass_of(name, top=1, limit=400, timeout=180):
    """返回 (klass*, [实例地址])；失败返回 (0, [])。"""
    cmd = ("%s --pid %d --class %s --top %d --limit %d 2>&1"
           % (TMP, pid(), name, top, limit))
    out = sh(cmd, timeout=timeout)
    kl = 0
    insts = []
    for line in out.splitlines():
        s = line.strip()
        if s.startswith("[class] SELECT klass*="):
            kl = int(s.split("klass*=")[1].split()[0], 16)
        elif s.startswith("obj="):
            try:
                insts.append(int(s.split("obj=")[1].strip(), 16))
            except ValueError:
                pass
    return kl, insts


def r3(rd, a):
    v = rd.read_f32([a, a + 4, a + 8])
    return (float(v[0]), float(v[1]), float(v[2]))


def grd(a, b):
    dx = a[0] - b[0]
    dh = ((a[1] - b[1]) + (a[2] - b[2])) / SQ2
    return (dx * dx + dh * dh) ** 0.5


# ---------------------------------------------------------------- 扫描

def struct_scan(rd, obj, span=0x400, pos_off=8, stride=0x18):
    """在一个实例对象里找「记录 stride 0x18、位置三元组在 +8」的数组。

    返回 [(addr, (x,y,z))]，addr 已经指向三元组第一个 float。
    """
    out = []
    try:
        buf = rd.block_bin(obj, span)
    except Exception:
        return out
    n = len(buf) // 4
    v = struct.unpack_from("<%df" % n, buf, 0)
    off = pos_off
    while off + 2 < n:
        x, y, z = v[off], v[off + 1], v[off + 2]
        if (abs(x) < 20 and abs(y) < 12 and abs(z) < 12
                and not (x == 0.0 and y == 0.0 and z == 0.0)
                and abs(y - z) < 1.5):
            # 下一记录同位置也像坐标 → 确认是数组
            n2 = off + stride // 4
            if n2 + 2 < n:
                y2, z2 = v[n2 + 1], v[n2 + 2]
                if abs(y2) < 12 and abs(z2) < 12 and abs(y2 - z2) < 1.5:
                    out.append((obj + off * 4, (x, y, z)))
        off += stride // 4
    return out


def hp_of(rd, obj):
    """实例里找 max==HP_FULL 的 fighter 字段组，返回 dict 或 None。"""
    try:
        buf = rd.block_bin(obj, 0x400)
    except Exception:
        return None
    n = len(buf) // 4
    v = struct.unpack_from("<%di" % n, buf, 0)
    for i in range(n - 8):
        if v[i + 8] == HP_FULL and 0 <= v[i] < HP_FULL + 1:
            return {"base": obj + i * 4, "cur": v[i], "max": v[i + 8]}
    return None


def probe(verbose=True):
    p = pid()
    rd = nrtread.open_reader()
    out = {"pid": p, "t": time.time(), "classes": {}, "tables": []}
    if verbose:
        print("[sem] pid=%d" % p)

    for name in CLASSES:
        kl, insts = klass_of(name)
        if verbose:
            print("  %-14s klass*=0x%x  insts=%d" % (name, kl, len(insts)))
        if not kl:
            continue
        rows = []
        for obj in insts[:400]:
            h = hp_of(rd, obj)
            ps = struct_scan(rd, obj)
            if not h and not ps:
                continue
            rows.append({"obj": "0x%x" % obj, "hp": h, "pos": ps})
        out["classes"][name] = {"klass": "0x%x" % kl, "n_inst": len(insts),
                                "rows": rows}
        if verbose:
            print("       有结构的实例 %d 个" % len(rows))

    # 血量表：所有 max==HP_FULL 的 base 去重
    seen = {}
    for c, d in out["classes"].items():
        for r in d["rows"]:
            if r["hp"]:
                seen[r["hp"]["base"]] = (c, r["hp"])
    out["tables"] = [{"base": "0x%x" % b, "cls": c, "cur": h["cur"],
                      "max": h["max"]} for b, (c, h) in seen.items()]
    if verbose:
        print("[sem] fighter tables: %d" % len(out["tables"]))
        for t in out["tables"]:
            print("      %s  cls=%-14s cur=%d" % (t["base"], t["cls"], t["cur"]))
    return out


def assign_roles(d):
    """用技能探针（掉血的那张是对手）给两张表定 self/opp。"""
    if len(d.get("tables", [])) < 2:
        return False
    ts = d["tables"][:2]
    bases = [int(t["base"], 16) for t in ts]
    rd = nrtread.open_reader()
    before = [rd.read_i32([b + 0x18])[0] for b in bases]
    import nrtnet
    act = nrtnet.ActClient()
    act.send("act1 10")
    time.sleep(1.2)
    after = [rd.read_i32([b + 0x18])[0] for b in bases]
    print("[sem] 探针 %s -> %s" % (before, after))
    dropped = [i for i in range(2) if after[i] < before[i]]
    if len(dropped) != 1:
        print("[sem] 探针未分出（技能落空），保留旧映射")
        return False
    o = dropped[0]
    s = 1 - o
    d["hp_self"] = "0x%x" % bases[s]
    d["hp_opp"] = "0x%x" % bases[o]
    print("[sem] self=0x%x  opp=0x%x" % (bases[s], bases[o]))
    return True


def pick_pos(d):
    """从有 hp 的实例里，把 stride-0x18 数组的第一个三元组当坐标。"""
    best = []
    for c, cd in d.get("classes", {}).items():
        for r in cd.get("rows", []):
            if not r.get("pos"):
                continue
            best.append((c, r["obj"], r["pos"][0]))
    if not best:
        return
    print("[sem] 候选坐标 %d 个：" % len(best))
    for c, obj, (addr, p) in best[:12]:
        print("      %-14s obj=%-16s pos@0x%-14x %s"
              % (c, obj, addr, tuple(round(v, 3) for v in p)))


def save(d):
    try:
        old = json.load(open(CACHE, encoding="utf-8"))
        old.update(d)
        d = old
    except Exception:
        pass
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    print("[sem] → %s" % CACHE)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--roles", action="store_true")
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()

    if a.show:
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            print("没有缓存")
            return 1
        print(json.dumps(d, ensure_ascii=False, indent=1)[:2000])
        print("缓存 pid=%s 现在=%s" % (d.get("pid"), pid()))
        return 0

    d = probe()
    if a.roles:
        assign_roles(d)
    pick_pos(d)
    save(d)
    return 0


if __name__ == "__main__":
    sys.exit(main())
