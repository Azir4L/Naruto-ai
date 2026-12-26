# -*- coding: utf-8 -*-
"""新版 1.80.80.8 的纯 dd 通道 self/opp 自动定位（不碰 nrtclass / nrtunity）。

流程（全部走 /proc/pid/mem 经 toybox dd，不触发腾讯 TP）：
  1) 9 槽同构指纹全内存扫描（sig9 判据：A B B A 0 B A 0 B、flag 全 1）→ 候选集
  2) HUD_RESET 复位 → 读全部候选基线
  3) nrtact 走 E → 读 → 变化幅度最大的 = SELF
  4) 走 W 回位
  5) panel.summon_enemy()（把对手传到我方脚下）→ 读 → 值变成 SELF 那个的 = OPP
  6) 复核：再读两次确认稳定；把结果写 models/transform.json（probe=dd_sig9）

用法（runtime/ 下）:
    py -u ../prog/locate2.py [--sec 2.5] [--write] [--budget 2400]
"""
import json
import os
import struct
import subprocess
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
RT = os.path.join(HERE, "..", "runtime")
sys.path.insert(0, RT)
import klass_rebase as KR  # noqa: E402
import mem_dd as MD  # noqa: E402
import nrtnet  # noqa: E402

CH = 8 * 1048576
SC = float(1 << 32)
ADB = "D:/leidian/LDPlayer14/adb.exe"
SER = "emulator-5554"


def arg(name, d=None, cast=str):
    return cast(sys.argv[sys.argv.index(name) + 1]) if name in sys.argv else d


def ipid():
    r = subprocess.run([ADB, "-s", SER, "shell", "pidof com.tencent.KiHan"],
                       capture_output=True, timeout=20)
    return int((r.stdout or b"").decode().strip().split()[0])


def sig9_buf(base, buf, absmax):
    # 必须先裁到 8 字节的整数倍；若长度为奇数个 8 字节，vals/flags 长度会差 1
    n = len(buf) // 8
    if n < 40:
        return []
    w = np.frombuffer(buf[:n * 8], dtype="<i8")
    if len(w) % 2:
        w = w[:-1]
    vals, flags = w[0::2], w[1::2]
    m = min(len(vals), len(flags))
    vals, flags = vals[:m], flags[:m]
    K = m - 8
    if K < 1:
        return []
    ok = flags[0:K] == 1
    for t in range(1, 9):
        ok &= flags[t:t + K] == 1
    A, B = vals[0:K], vals[1:1 + K]
    ok &= (A == vals[3:3 + K]) & (A == vals[6:6 + K])
    ok &= (B == vals[2:2 + K]) & (B == vals[5:5 + K]) & (B == vals[8:8 + K])
    ok &= (vals[4:4 + K] == 0) & (vals[7:7 + K] == 0)
    ok &= A != B
    if not ok.any():
        return []
    idx = np.nonzero(ok)[0]
    a_v, b_v = A[idx] / SC, B[idx] / SC
    g = (np.abs(a_v) < absmax) & (np.abs(b_v) < absmax)
    idx, a_v, b_v = idx[g], a_v[g], b_v[g]
    return [(base + int(i) * 16, float(x), float(y))
            for i, x, y in zip(idx.tolist(), a_v.tolist(), b_v.tolist())]


def scan_sig9(pid, budget, absmax=40.0):
    rows = KR.maps_rows(pid)
    segs = sorted([(lo, hi) for lo, hi, perm, name in rows
                   if perm.startswith("rw") and not name and (hi - lo) >= (1 << 20)])
    t0, pts, used = time.time(), [], 0.0
    for lo, hi in segs:
        if used > budget:
            break
        a = lo
        while a < hi:
            n = int(min(CH, hi - a))
            b = MD.read(pid, a, n, gap=0.0)
            if b:
                pts.extend(sig9_buf(a, b, absmax))
                a += len(b) - (len(b) % 16)
            else:
                a += n
            used += n / 1048576.0
        if not MD.alive(pid):
            break
    print("[sig9] 候选 %d 个 / 扫 %.0f MB / %.1fs"
          % (len(pts), used, time.time() - t0), flush=True)
    return pts


def pos(pid, addr):
    b = MD.read(pid, addr, 96, gap=0.0)
    if not b or len(b) < 96:
        return None
    w = [struct.unpack_from("<qq", b, k * 16)[0] / SC for k in range(6)]
    return (w[0], w[1])


def reset_btn():
    for _ in range(2):
        subprocess.run([ADB, "-s", SER, "shell", "input", "tap", "1024", "88"], timeout=20)
        time.sleep(0.5)
    time.sleep(2.0)


def main():
    sec = float(arg("--sec", "2.5", float))
    budget = float(arg("--budget", "2400", float))
    do_write = "--write" in sys.argv
    pid = ipid()
    print("[pid %d]" % pid, flush=True)

    cands = scan_sig9(pid, budget)
    if not cands:
        print("[fail] 没有 9 槽同构候选")
        return
    addrs = [h for h, _, _ in cands]
    uniq = sorted(set(addrs))
    print("[uniq] %d 个地址" % len(uniq), flush=True)
    for h in uniq:
        print("   0x%x" % h)

    os.chdir(RT)
    import panel
    act = nrtnet.ActClient()

    # ★★ 2026-11-15：走位探针第三次改通道。
    #   1.79 时代 slot0 `move` 有效 → 1.80.80.8 起 **nrtact 的 uinput 注入整体失效**
    #   （move / act1 / rawdown 全部等于待机 frame_diff 0.7~0.9）。
    #   唯一有效通道 = `adb shell input motionevent DOWN/MOVE/UP`
    #   （实测八向 frame_diff 45~49，待机 0.5~0.85）。
    #   几何见 runtime/touch_stick.py：(470,1300) r=320，S 用特殊按下点。
    import touch_stick as TS

    use_legacy = "--legacy-walk" in sys.argv

    def walk(d):
        if use_legacy:
            act.send("reset")
            act.send("move %d" % d)
            time.sleep(sec)
            act.send("move 8")
        else:
            # 先往反向拉开距离，否则贴墙时该方向测不出位移
            TS.pull_away(d, hold=1.2, settle=0.35)
            TS.push(d, hold=sec, settle=0.05)
        time.sleep(0.6)
        act.send("reset")

    reset_btn()
    B0 = {a: pos(pid, a) for a in uniq}
    walk(2)
    time.sleep(0.3)
    B1 = {a: pos(pid, a) for a in uniq}
    walk(6)
    time.sleep(0.3)
    B2 = {a: pos(pid, a) for a in uniq}

    # SELF：只有「我方」那个结构会随走位变化（其余全 0），
    # 方向贴不贴墙不确定，所以取 max(d1,d2) 而不是要求「走E变、走W回」。
    best = None
    print("\n[self 判别] addr           d(B0,B1)   d(B0,B2)   max")
    for a in uniq:
        p0, p1, p2 = B0[a], B1[a], B2[a]
        if not (p0 and p1 and p2):
            continue
        d1 = abs(p1[0] - p0[0]) + abs(p1[1] - p0[1])
        d2 = abs(p2[0] - p0[0]) + abs(p2[1] - p0[1])
        mx = max(d1, d2)
        mark = ""
        if mx > 1.0:
            mark = "  <== SELF"
            if best is None or mx > best[1]:
                best = (a, mx)
        print(" 0x%-14x %9.3f  %9.3f  %9.3f%s" % (a, d1, d2, mx, mark))
    if best is None:
        print("[fail] 没有地址满足 SELF 判据（走位可能完全没有发生，检查 nrtact move）")
        act.close()
        return
    self_addr = best[0]
    self_pos = B0[self_addr]
    print("\n[SELF] 0x%x  pos=(%.3f, %.3f)  d=%.3f"
          % (self_addr, self_pos[0], self_pos[1], best[1]))

    # OPP：summon_enemy 后值 == self 当前位置
    panel.summon_enemy()
    time.sleep(2.6)
    B3 = {a: pos(pid, a) for a in uniq}
    ps = B3[self_addr]
    print("\n[opp 判别] summon 后 self=(%.3f, %.3f)" % (ps[0], ps[1]))
    opp = []
    for a in uniq:
        p = B3[a]
        if not p or a == self_addr:
            continue
        if abs(p[0] - ps[0]) < 0.05 and abs(p[1] - ps[1]) < 0.05:
            opp.append(a)
    print("[opp 候选] %d 个" % len(opp))
    for a in opp:
        print("   0x%x  B0=%s" % (a, B0[a]))

    # 复核：走开一步，看哪个 opp 候选跟着对手（而不是跟着我方）
    result = {"pid": pid, "self_t": hex(self_addr), "self_pos": list(self_pos),
              "klass": None, "probe": "dd_sig9", "t": time.time()}
    if opp:
        opp_addr = opp[0]
        walk(2)
        time.sleep(0.3)
        pa, pb = pos(pid, self_addr), pos(pid, opp_addr)
        print("\n[复核 走E] self=%s  opp=%s" % (pa, pb))
        if pa and pb:
            moved_self = abs(pa[0] - ps[0]) + abs(pa[1] - ps[1])
            moved_opp = abs(pb[0] - ps[0]) + abs(pb[1] - ps[1])
            print("  self 位移 %.3f / opp 位移 %.3f" % (moved_self, moved_opp))
            if moved_opp < 0.5 and moved_self > 1.0:
                print("  -> opp 未跟随我方走位，确认是独立实体")
            elif moved_opp > 1.0:
                print("  -> 警告：opp 也跟着我方动，可能是跟随节点")
        result["opp_t"] = hex(opp_addr)
        result["opp_pos"] = [pb[0], pb[1]] if pb else None

    print("\n[RESULT] " + json.dumps(result, ensure_ascii=False))
    if do_write:
        p = os.path.join(RT, "..", "models", "transform.json")
        json.dump(result, open(p, "w"), indent=1)
        print("[written] models/transform.json")
    act.close()


if __name__ == "__main__":
    main()
