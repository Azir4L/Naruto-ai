# -*- coding: utf-8 -*-
"""在结构扫描结果上做「召唤前后差分」，找出对手的坐标三元组。

输入：`ckpt/_struct_scan.json` 的 3829 个候选地址（已按 Q32.32 +
  flag==1 + y==0 判据筛过）。
做法：按「所在段」分组 → 每段读一次 → 提取所有候选坐标 → 快照 A
  → `panel.summon_enemy()` → 再读 → 快照 B → 报位移最大的候选。

为什么这样做：`nrtclass --class KHTransform` 只回 111 个实例、结构合格的
  只有 2 个（同坐标 = 我方），对手的 transform 不在那份列表里；而按字节
  布局扫出来的 3829 个候选里必然包含它，用「召唤让它瞬移」来定位。

用法: py -u _opp_diff_struct.py
"""
import json
import os
import re
import subprocess
import sys
import time

import numpy as np

import mem_dd as MD

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
IN = os.path.join(HERE, "..", "ckpt", "_struct_scan.json")
OUT = os.path.join(HERE, "..", "ckpt", "_opp_diff_struct.json")
Q = 4294967296.0
ARENA = 14.0


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


def maps_rows(pid):
    r = subprocess.run([ADB, "shell", "cat /proc/%d/maps" % pid],
                       capture_output=True, timeout=60)
    txt = (r.stdout or b"").decode("utf-8", "replace")
    rows = []
    for L in txt.splitlines():
        L = L.rstrip()
        if "-" not in L:
            continue
        try:
            rng, rest = L.split(None, 1)
            lo_s, hi_s = rng.split("-")
            rows.append((int(lo_s, 16), int(hi_s, 16)))
        except Exception:
            continue
    return rows


def read_at(pid, addr, ln=0x30):
    b = MD.read(pid, addr, ln, gap=0)
    if not b or len(b) < ln:
        return None
    def comp(o):
        return int.from_bytes(b[o:o + 8], "little", signed=True) / Q
    return (comp(0), comp(0x10), comp(0x20))


def snap(pid, addrs):
    out = {}
    for a in addrs:
        p = read_at(pid, a)
        if p:
            out[a] = p
    return out


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    d = json.load(open(IN, "r", encoding="utf-8"))
    hits = [int(h[0]) for h in d["hits"]]
    print("[od] 候选 %d 个  (扫描时 pid=%s, 现在 pid=%d)" % (len(hits), d.get("pid"), pid),
          flush=True)
    if d.get("pid") != pid:
        print("[od] ⚠ pid 变了，候选已失效，需要重跑 _scan_struct.py")
        return 3

    A = snap(pid, hits)
    print("[od] 快照 A %d/%d 可读" % (len(A), len(hits)), flush=True)

    try:
        import panel as PN
        print("[od] summon_enemy()", flush=True)
        PN.summon_enemy()
    except Exception as e:
        print("[od] summon EXC", e, flush=True)
    time.sleep(2.6)

    B = snap(pid, hits)
    print("[od] 快照 B %d/%d 可读" % (len(B), len(hits)), flush=True)

    common = set(A) & set(B)
    movers = []
    for a in common:
        p0, p1 = A[a], B[a]
        dx = abs(p1[0] - p0[0])
        dz = abs(p1[2] - p0[2])
        m = max(dx, dz)
        if m > 0.3 and m < 40.0:
            movers.append((m, a, p0, p1))
    movers.sort(reverse=True)
    print("[od] movers=%d" % len(movers), flush=True)
    for m, a, p0, p1 in movers[:15]:
        print("   %#x d=%.2f (%.2f,%.2f) -> (%.2f,%.2f)"
              % (a, m, p0[0], p0[2], p1[0], p1[2]), flush=True)

    cache = os.path.join(HERE, "..", "models", "transform.json")
    tc = json.load(open(cache, "r", encoding="utf-8")) if os.path.exists(cache) else {}
    self_t = tc.get("self_t")
    self_ref = None
    if self_t:
        sa = int(self_t, 16)
        # transform 内部 +0x50 / +0x80 等槽位也是同一三元组，可能被单独命中
        self_ref = [a for a in common if sa <= a < sa + 0x200]
        print("[od] self 对象内部命中 %d 个: %s"
              % (len(self_ref), [hex(x) for x in self_ref[:8]]), flush=True)

    pick = [m for m in movers if not self_ref or m[1] not in self_ref]
    if pick:
        m, a, p0, p1 = pick[0]
        tc["opp_t"] = "%#x" % a
        tc["pid"] = pid
        tc["t"] = time.time()
        tc["probe"] = (tc.get("probe") or "") + "+structsummon"
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(tc, f, ensure_ascii=False, indent=1)
        print("[od] → opp_t=%#x (%.2f,%.2f) → %s" % (a, p1[0], p1[2], cache), flush=True)
    else:
        print("[od] 没找到可用 opp（movers 为空或全是 self 内部槽）", flush=True)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "t": time.time(),
                   "movers": [{"a": "%#x" % a, "d": round(m, 3),
                               "from": p0, "to": p1} for m, a, p0, p1 in movers[:80]],
                   "n_cand": len(hits), "n_movers": len(movers)}, f,
                  ensure_ascii=False, indent=1)
    print("[od] → %s" % OUT, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
