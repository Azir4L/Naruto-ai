# -*- coding: utf-8 -*-
"""用「复位」而不是「改变敌人位置」做差分，找对手坐标。

★ 为什么换触发：
  `改变敌人位置`（BTN_MOVE_ENEMY）是把对手传送到我方身上。当双方本来就
  贴身（截图 md1.png 里迪达拉和佐助几乎重合）时，这一步不产生任何位移
  → 上一轮 `_opp_diff_struct.py` 的 movers=0 就是这个原因，不是候选错了。
  `复位`（HUD_RESET，顶栏 1024,88）会把双方都送回出生点，两端都会有明显位移。

输入：`ckpt/_struct_scan.json` 的候选地址（必须与当前 pid 一致）。

用法: py -u _opp_diff_reset.py
"""
import json
import os
import subprocess
import sys
import time

import mem_dd as MD

ADB = MD.ADB
HERE = os.path.dirname(os.path.abspath(__file__))
IN = os.path.join(HERE, "..", "ckpt", "_struct_scan.json")
OUT = os.path.join(HERE, "..", "ckpt", "_opp_diff_reset.json")
Q = 4294967296.0


def real_pid():
    r = subprocess.run([ADB, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=60)
    s = (r.stdout or b"").decode("utf-8", "replace").strip()
    return int(s.split()[0]) if s else None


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


def tap(x, y, w=1.2):
    subprocess.run([ADB, "shell", "input", "tap", str(x), str(y)],
                   capture_output=True, timeout=40)
    time.sleep(w)


def main():
    pid = real_pid()
    if not pid:
        print("游戏没在跑")
        return 2
    d = json.load(open(IN, "r", encoding="utf-8"))
    if d.get("pid") != pid:
        print("[rd] ⚠ pid 变了（扫描时 %s，现在 %d）→ 需重跑 _scan_struct.py"
              % (d.get("pid"), pid))
        return 3
    hits = [int(h[0]) for h in d["hits"]]
    print("[rd] 候选 %d 个 pid=%d" % (len(hits), pid), flush=True)

    A = snap(pid, hits)
    print("[rd] 快照 A %d" % len(A), flush=True)

    # 复位两次（一次只回一部分血/位置）
    tap(1024, 88, 1.8)
    tap(1024, 88, 1.8)
    time.sleep(1.6)

    B = snap(pid, hits)
    print("[rd] 快照 B %d" % len(B), flush=True)

    movers = []
    for a in set(A) & set(B):
        p0, p1 = A[a], B[a]
        m = max(abs(p1[0] - p0[0]), abs(p1[2] - p0[2]))
        if 0.3 < m < 40.0:
            movers.append((m, a, p0, p1))
    movers.sort(reverse=True)
    print("[rd] movers=%d" % len(movers), flush=True)
    for m, a, p0, p1 in movers[:25]:
        print("   %#x d=%.2f (%.2f,%.2f) -> (%.2f,%.2f)"
              % (a, m, p0[0], p0[2], p1[0], p1[2]), flush=True)

    cache = os.path.join(HERE, "..", "models", "transform.json")
    tc = json.load(open(cache, "r", encoding="utf-8")) if os.path.exists(cache) else {}
    self_t = tc.get("self_t")
    self_a = int(self_t, 16) if self_t else None

    # 我方 transform 内部槽位（+0x00..+0x200 内）全部剔除
    def is_self_slot(a, t):
        return t is not None and t <= a < t + 0x200

    cand = [(m, a, p1) for m, a, p0, p1 in movers if not is_self_slot(a, self_a)]
    if self_a is not None:
        print("[rd] 我方 self_t=%#x，剔掉其内部槽后剩 %d"
              % (self_a, len(cand)), flush=True)

    if cand:
        m, a, p1 = cand[0]
        tc["opp_t"] = "%#x" % a
        tc["pid"] = pid
        tc["t"] = time.time()
        tc["probe"] = (tc.get("probe") or "") + "+structreset"
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(tc, f, ensure_ascii=False, indent=1)
        print("[rd] → opp_t=%#x pos=(%.2f,%.2f) d=%.2f" % (a, p1[0], p1[2], m), flush=True)
    else:
        print("[rd] 无可用 opp 候选", flush=True)

    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "t": time.time(),
                   "movers": [{"a": "%#x" % a, "d": round(m, 3),
                               "from": p0, "to": p1} for m, a, p0, p1 in movers[:120]],
                   "n_cand": len(hits), "n_movers": len(movers)}, f,
                  ensure_ascii=False, indent=1)
    print("[rd] → %s" % OUT, flush=True)
    return 0


if __name__ == "__main__":
    sys.exit(main())
