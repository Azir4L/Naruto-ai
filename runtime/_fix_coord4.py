# -*- coding: utf-8 -*-
"""用 nrtclass 的真 KHPlayerActor 实例列表 → +0x050 拿 transform → 拖拽定 self/opp。

★ 为什么走 actor 链而不是直接扫 KHTransform：
  `nrtclass --class KHTransform` 返回的 111 个实例里只有 1 个结构合格（那就是
  self），对手的 transform 根本不在那份列表里（被 metadata 段的静态引用挤占）。
  actor 列表（260 个）里每个 actor 的 +0x050 才指向它自己的 transform。

用法: py -u _fix_coord4.py [--no-drag]
"""
import json
import os
import re
import subprocess
import sys
import time

import mem_dd as MD
import transform as T

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
OUT = os.path.join(HERE, "..", "models", "transform.json")
Q = 4294967296.0
ARENA = 14.0
ACTOR_TRANSFORM = 0x050
ACTOR_AI_ACTIVE = 0x368


def sh(c, to=240):
    r = subprocess.run([ADB, "shell", c], capture_output=True, timeout=to)
    return (r.stdout or b"").decode("utf-8", "replace")


def real_pid():
    s = sh("pidof com.tencent.KiHan").strip()
    return int(s.split()[0]) if s else None


def collect_actors(pid, use_cache=True):
    p = os.path.join(CAP, "act_objs.txt")
    txt = None
    if use_cache and os.path.exists(p):
        txt = open(p, "r", encoding="utf-8", errors="replace").read()
        if "obj=" not in txt:
            txt = None
    if txt is None:
        txt = sh("timeout 200 /data/local/tmp/nrtclass --pid %d --class KHPlayerActor "
                 "--top 3 --limit 400 2>&1" % pid)
        with open(p, "w", encoding="utf-8") as f:
            f.write(txt)
    return [int(m.group(1), 16) for m in re.finditer(r"obj=(0x[0-9a-fA-F]+)", txt)]


def rd64(pid, a):
    b = MD.read(pid, a, 8, gap=0)
    if not b or len(b) < 8:
        return None
    return int.from_bytes(b[:8], "little")


def rd32(pid, a):
    b = MD.read(pid, a, 4, gap=0)
    if not b or len(b) < 4:
        return None
    return int.from_bytes(b[:4], "little")


def read_pos(pid, t):
    b = MD.read(pid, t, 0xB0, gap=0)
    if not b or len(b) < 0xB0:
        return None
    def comp(off):
        v = int.from_bytes(b[off:off + 8], "little", signed=True)
        fl = int.from_bytes(b[off + 8:off + 16], "little")
        return v / Q, fl
    x, fx = comp(0x80)
    y, fy = comp(0x90)
    z, fz = comp(0xA0)
    head = int.from_bytes(b[0:8], "little")
    return (x, y, z), (fx, fy, fz), head


def ok_pos(p, flags):
    if not p:
        return False
    if flags != (1, 1, 1):
        return False
    if abs(p[1]) > 0.05:
        return False
    if abs(p[0]) > ARENA or abs(p[2]) > ARENA:
        return False
    if abs(p[0]) < 0.01 and abs(p[2]) < 0.01:
        return False
    return True


def drag(dx, dy=0, ms=1500):
    x, y = T.STICK
    subprocess.run([ADB, "shell", "input", "swipe",
                    str(x), str(y), str(x + dx), str(y + dy), str(ms)],
                   capture_output=True, timeout=max(8.0, ms / 1000.0 + 5))


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    tk = T.klass_safe("KHTransform")
    ak = T.klass_safe("KHPlayerActor")
    print("[fx4] pid=%d tf_klass=%#x actor_klass=%#x" % (pid, tk, ak), flush=True)

    acts = collect_actors(pid)
    print("[fx4] actor 实例 %d 个" % len(acts), flush=True)

    pairs = []
    for a in acts:
        t = rd64(pid, a + ACTOR_TRANSFORM)
        if not t or t < 0x10000:
            continue
        h = rd64(pid, t)
        if h != tk:
            continue
        r = read_pos(pid, t)
        if not r:
            continue
        pos, flags, head = r
        if not ok_pos(pos, flags):
            continue
        ai = rd32(pid, a + ACTOR_AI_ACTIVE)
        pairs.append({"a": a, "t": t, "pos": pos, "ai": ai})
    print("[fx4] actor→transform 合格 %d 个" % len(pairs), flush=True)
    for p in pairs[:20]:
        print("   actor=%#x tf=%#x ai=%s pos=(%.3f,%.3f,%.3f)"
              % (p["a"], p["t"], p["ai"], *p["pos"]), flush=True)
    if not pairs:
        print("[fx4] 没有合格 pair")
        return 3

    if "--no-drag" in sys.argv:
        return 0

    tot = {p["t"]: 0.0 for p in pairs}
    base = {p["t"]: p["pos"] for p in pairs}
    for dx, dy, nm in ((340, 0, "E"), (-340, 0, "W"), (0, -340, "N"), (0, 340, "S")):
        drag(dx, dy)
        time.sleep(0.6)
        moved = []
        for p in pairs:
            r = read_pos(pid, p["t"])
            if not r:
                continue
            q = r[0]
            d = max(abs(q[0] - base[p["t"]][0]), abs(q[2] - base[p["t"]][2]))
            if 0.05 < d < 30.0:
                tot[p["t"]] += d
                moved.append((p["t"], d, q))
            base[p["t"]] = q
        print("   drag %s movers=%d %s" % (nm, len(moved),
              " ".join("%#x:%.2f" % (t, d) for t, d, _ in moved[:5])), flush=True)

    best = sorted(tot.items(), key=lambda kv: -kv[1])
    print("[fx4] 累计位移 top6: %s" % [(hex(t), round(d, 2)) for t, d in best[:6]], flush=True)
    if not best or best[0][1] < 0.5:
        print("[fx4] 无跟随者")
        return 4

    self_t = best[0][0]
    others = [t for t, d in best if t != self_t]
    self_pos = read_pos(pid, self_t)[0]
    print("[fx4] self_t=%#x pos=(%.3f,%.3f,%.3f)" % (self_t, *self_pos), flush=True)

    opp_t = None
    # 优先：位移较小但位置在场地内、离 self 不远的（对手不会因为我方拖拽而移动）
    if others:
        opp_t = others[0]
        op = read_pos(pid, opp_t)[0]
        print("[fx4] opp_t=%#x pos=(%.3f,%.3f,%.3f) (moved %.2f)"
              % (opp_t, op[0], op[1], op[2], tot[opp_t]), flush=True)

    d = {"pid": pid, "t": time.time(), "n_cand": len(pairs),
         "self_actor": None, "opp_actor": None,
         "self_t": "%#x" % self_t,
         "opp_t": ("%#x" % opp_t) if opp_t else None,
         "probe": "nrtclass-actor+4drag",
         "klass": "%#x" % tk}
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    print("[fx4] → %s" % d, flush=True)
    print("[fx4] alive", real_pid() == pid, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
