# -*- coding: utf-8 -*-
"""opp9.py —— 专门找「对手」的 9 槽坐标结构。

为什么需要单独一遍
------------------
`prog/locate2.py` 是「先扫描、后召唤」：扫描那一刻对手可能还没实例化，
所以只出 2 个候选、其中 1 个是死的（locate2 2026-11-15 实测：
候选 2 个，`0x7c596d637020` 判为 SELF，另一个 d=0）。
本脚本反过来：**先把敌人召唤出来，再扫描**，然后按
    「与已知 self 同值」→ 刚被召唤过来的对手
    「与 self 值不同但活」→ 其它 actor / 木桩
分组报告。

sig9 的严格形态（沿用 prog/sig9.py）：
    idx   0    1    2    3    4    5    6    7    8
    val   A    B    B    A    0    B    A    0    B
flag（每槽 +8）必须全为 1；A/B 是 Q32.32 定点。
★ 注意 A == B 的情形要保留 —— 对手被召唤到与我方同一点时两者的
  A/B 完全相等，sig9.py 里的 `A != B` 判据会把它们一起过滤掉。
"""
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(os.path.dirname(HERE), "runtime")
sys.path.insert(0, RT)
sys.path.insert(0, HERE)

import klass_rebase as KR   # noqa: E402
import mem_dd as MD         # noqa: E402

CH = 8 * 1048576
SC = float(1 << 32)


def scan_buf(base, buf, absmax, allow_equal=True):
    n = len(buf) // 8
    if n < 40:
        return []
    w = np.frombuffer(buf[:n * 8], dtype="<i8")
    vals = w[0::2]
    flags = w[1::2]
    m = len(vals)
    if m < 9:
        return []
    K = m - 8
    ok = (flags[0:0 + K] == 1)
    for t in range(1, 9):
        ok &= (flags[t:t + K] == 1)
    if not ok.any():
        return []
    A = vals[0:0 + K]
    B = vals[1:1 + K]
    ok &= (A == vals[3:3 + K]) & (A == vals[6:6 + K])
    ok &= (B == vals[2:2 + K]) & (B == vals[5:5 + K]) & (B == vals[8:8 + K])
    ok &= (vals[4:4 + K] == 0) & (vals[7:7 + K] == 0)
    if not allow_equal:
        ok &= (A != B)
    if not ok.any():
        return []
    idx = np.nonzero(ok)[0]
    a_v = A[idx] / SC
    b_v = B[idx] / SC
    lim = float(absmax)
    good = (np.abs(a_v) < lim) & (np.abs(b_v) < lim)
    idx, a_v, b_v = idx[good], a_v[good], b_v[good]
    return [(base + int(i) * 16, float(x), float(y))
            for i, x, y in zip(idx.tolist(), a_v.tolist(), b_v.tolist())]


def self_addr_from_cache():
    p = os.path.join(os.path.dirname(HERE), "models", "transform.json")
    try:
        d = json.load(open(p, encoding="utf-8"))
        return int(d["self_t"], 16), d.get("pid"), d.get("self_pos")
    except Exception:
        return 0, None, None


def main():
    pid = int(sys.argv[1]) if len(sys.argv) > 1 else None
    if pid is None:
        import nrtnet  # noqa: F401  只为拿到 pid 口径一致
        pid = KR.cur_pid()
    out = os.path.join(os.path.dirname(HERE), ".cap", "opp9.json")
    budget = 2700.0
    absmax = 40.0

    self_t, cpid, self_pos = self_addr_from_cache()
    print("[cache] self_t=%s pid=%s pos=%s" % (hex(self_t) if self_t else None,
                                               cpid, self_pos), flush=True)

    os.chdir(RT)
    import panel
    print("[step] 召唤敌人（让对手结构实例化）…", flush=True)
    try:
        panel.summon_enemy()
    except Exception as e:
        print("[warn] summon_enemy 失败：%r" % (e,), flush=True)
    time.sleep(2.6)

    rows = KR.maps_rows(pid)
    segs = [(lo, hi) for lo, hi, perm, name in rows
            if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)]
    segs.sort()
    total = sum(hi - lo for lo, hi in segs) / 1048576.0
    print("[plan] %d 段 / %.0f MB" % (len(segs), total), flush=True)

    t0 = time.time()
    pts = []
    used = 0.0
    for si, (lo, hi) in enumerate(segs):
        if used > budget:
            print("[stop] 预算用尽 %.0f MB" % used, flush=True)
            break
        a = lo
        while a < hi:
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if b:
                pts.extend(scan_buf(a, b, absmax, allow_equal=True))
                a += len(b) - (len(b) % 16)
            else:
                a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            print("[dead] 进程消失 @seg %d" % si, flush=True)
            break
        if si % 20 == 0:
            print("  seg %d/%d used %.0f MB hits %d  %.0fs"
                  % (si, len(segs), used, len(pts), time.time() - t0), flush=True)

    print("[done] %d 命中 / %.0f MB / %.1fs" % (len(pts), used, time.time() - t0),
          flush=True)

    groups = {}
    for h, A, B in pts:
        groups.setdefault((round(A, 3), round(B, 3)), []).append(h)

    print("\n[groups] 不同 (A,B) %d 个" % len(groups))
    for (A, B), v in sorted(groups.items(), key=lambda kv: -len(kv[1]))[:20]:
        tag = ""
        if self_pos and abs(A - self_pos[0]) < 0.01 and abs(B - self_pos[1]) < 0.01:
            tag = "  <== 与我方缓存位置相同（对手应该被召唤到这里）"
        print("  A=%8.3f B=%8.3f  n=%d%s" % (A, B, len(v), tag))
        print("      " + " ".join("0x%x" % x for x in v[:10]))

    json.dump({"pid": pid, "t": time.time(), "self_t": hex(self_t) if self_t else None,
               "self_pos": self_pos,
               "pts": [[h, A, B] for h, A, B in pts]},
              open(out, "w", encoding="utf-8"))
    print("\n写入 %s" % out)


if __name__ == "__main__":
    main()
