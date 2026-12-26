"""pos_full.py —— 整段向量化差分找我方世界坐标（不预设站立高度带）

为什么去掉高度带
----------------
上一轮用 y∈(-2.25,-1.80) 的窄带，192 MB 段里只有 28582 个候选、其中只有 34 个
随按键移动 —— 说明我方的真实坐标三元组根本不在那个高度带上（或被带过滤掉）。
本版不再用任何高度先验，把整段每个 float 位置都当候选，用「必须被四个方向驱动」
这条硬判据筛。

为什么不慢
----------
段级整段快照 = 192 MB / 256 KB = 768 次 RPC ≈ 3 s。每个按键后整段读一遍再按索引取值，
比「对十万个地址逐个 read3()」快两个数量级。全程只保留一份数组（峰值 ~200 MB）。

判据（全部是必要条件）
  1. 按 W 后 |d|∈[0.30,8.0] 且 |dy|<0.12（角色水平移动）
  2. 按 S 后也有位移，且 W/S 夹角 > 150°（反平行）
  3. 再按 W 与第一次 W 夹角 < 15°（可重复）
  4. 按 D 与 W 夹角 55°~125°（正交）
  5. |dW|≈|dS|≈|dW2|，两两差 < 30%（8 向同速）
  6. 静置连读稳定

用法
    py pos_full.py              # 长按复位 + 全流程
    py pos_full.py --no-reset   # 不重开局
    py pos_full.py --verify     # 四向复核
"""
import argparse
import json
import math
import os
import struct
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import nrtnet           # noqa: E402
import nrt_stick as S   # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_self.json")
FIELD = os.path.join(HERE, "..", "models", "pos_field.json")
MAXB = 256 * 1024
BLK = 1024 * 1024
OPP_T = (4.0, -2.0, 2.8)
FLAT = 0.12
SURV_CAP = 2500000
BOX_X = (-13.0, 13.0)
BOX_Y = (-3.20, -0.60)
BOX_Z = (-10.0, 10.0)


def _addr(v):
    return int(v, 16) if isinstance(v, str) else int(v)


def readsegs():
    import relaunch as R
    pid = N.pid()
    out = R.su("cat /proc/%s/maps" % pid).stdout or ""
    segs = []
    for line in out.splitlines():
        q = line.split()
        if len(q) < 2 or "rw" not in q[1]:
            continue
        if len(q) > 5 and q[5].startswith("/"):
            continue
        try:
            lo, hi = [int(x, 16) for x in q[0].split("-")]
        except Exception:
            continue
        sz = hi - lo
        if sz < 16 * 1024 * 1024 or sz > 512 * 1024 * 1024:
            continue
        segs.append((sz, lo, hi))
    segs.sort(reverse=True)
    return pid, segs


def readseg(rd, lo, hi, chunk=MAXB):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(chunk, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            b = None
        if not b or len(b) != ln:
            return None
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def gather(rd, lo, hi, idx):
    """整段读一次，取 idx 处连续三个 float → (N,3)"""
    a = readseg(rd, lo, hi)
    if a is None:
        return None
    return np.stack([a[idx], a[idx + 1], a[idx + 2]], axis=1).astype(np.float64)


def press(act, direction, hold=1.0, settle=0.30):
    S.move_dir(act, direction, hold=hold, settle=0.0)
    time.sleep(settle)


def tri_norms(d):
    return np.sqrt(d[:-2] ** 2 + d[1:-1] ** 2 + d[2:] ** 2)


def r3(rd, a):
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def d3(a, b):
    return None if not (a and b) else tuple(b[i] - a[i] for i in range(3))


def mg(d):
    return math.sqrt(sum(v * v for v in d)) if d else 0.0


def angv(x, y):
    if not x or not y:
        return 180.0
    if mg(x) < 1e-6 or mg(y) < 1e-6:
        return 180.0
    return math.degrees(math.acos(max(-1.0, min(1.0,
        sum(x[i] * y[i] for i in range(3)) / (mg(x) * mg(y))))))


def rowwise_ang(A, B):
    na = np.linalg.norm(A, axis=1)
    nb = np.linalg.norm(B, axis=1)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.einsum("ij,ij->i", A, B) / (na * nb)
    out = np.degrees(np.arccos(np.clip(np.nan_to_num(c, nan=1.0), -1.0, 1.0)))
    out[~np.isfinite(out)] = 180.0
    return out


# ---------------------------------------------------------------------------
# 正式实现：每次按键后立刻存一份（4 份，每份仅存活 1 轮，峰值 2 份）
# ---------------------------------------------------------------------------
def run(reset=True):
    import relaunch as R
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    pid, segs = readsegs()
    print("[full] pid=%s  匿名 rw 大段 %d 个" % (pid, len(segs)))
    if reset:
        print("[full] 长按复位 1.6 s（我方也回初始位）…")
        R.su("input swipe 1024 88 1024 88 1600")
        time.sleep(9.0)
        print("[full] 焦点 %s" % (R.focus() or "?"))

    lo = hi = 0
    arr0 = None
    for sz, l, h in segs:
        t0 = time.time()
        a = readseg(rd, l, h)
        if a is None:
            continue
        x, y, z = a[:-2], a[1:-1], a[2:]
        with np.errstate(invalid="ignore"):
            m = ((np.abs(x - OPP_T[0]) <= 0.06) & (np.abs(y - OPP_T[1]) <= 0.06)
                 & (np.abs(z - OPP_T[2]) <= 0.06))
        hit = np.nonzero(m)[0]
        print("   %#013x-%#013x %5.0f MB 敌人候选 %d  (%.1fs)"
              % (l, h, sz / 1048576.0, hit.size, time.time() - t0))
        if hit.size:
            lo, hi, arr0 = l, h, a
            i = int(hit[0])
            opp = lo + i * 4
            ov = [round(float(a[i + k]), 3) for k in range(3)]
            print("[full] 敌人 = %#x %s" % (opp, tuple(ov)))
            f = {}
            if os.path.exists(FIELD):
                f = json.load(open(FIELD, encoding="utf-8"))
            f.update(opp_cur=hex(opp), opp_t=hex(opp), opp_pos=ov, pid=pid)
            json.dump(f, open(FIELD, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            break
    if arr0 is None:
        print("[full] 没找到敌人（是否已复位到初始位？）")
        return None
    L = arr0.size
    print("[full] 段内 float %d，三元组候选 %d" % (L, L - 2))

    print("\n[full] W 1.0 s → 整段差分")
    press(act, 0, 1.0)
    t0 = time.time()
    vW1 = readseg(rd, lo, hi)
    print("[full] 快照 %.1fs" % (time.time() - t0))
    if vW1 is None:
        return None

    surv = []
    for base in range(0, L, BLK):
        n = min(BLK, L - base)
        if n < 8:
            break
        d = vW1[base:base + n] - arr0[base:base + n]
        nm = tri_norms(d)
        dy = np.abs(d[1:-1])
        with np.errstate(invalid="ignore"):
            m = (nm > 0.30) & (nm < 8.0) & (dy < FLAT) & np.isfinite(nm)
        idx = np.nonzero(m)[0]
        if idx.size:
            surv.append((base + idx).astype(np.int64))
    surv = np.concatenate(surv) if surv else np.zeros(0, dtype=np.int64)
    print("[full] W 后有水平位移 %d 个" % surv.size)
    if surv.size == 0:
        print("[full] 空：W 没驱动任何位置（检查注入 / 是否还在入场动画）")
        return None
    if surv.size > SURV_CAP:
        # 只截断极端情况；正常 30~50 万个全部保留（一次快照后按索引取值是 numpy 操作）
        surv = np.sort(surv)
        print("[full] 超过上限，保留全部 %d 个（不按幅度排序，避免误删真目标）" % surv.size)

    def take(a):
        return np.stack([a[surv], a[surv + 1], a[surv + 2]], axis=1).astype(np.float64)

    A0 = take(arr0)
    AW1 = take(vW1)
    del arr0, vW1

    print("\n[full] S 1.0 s")
    press(act, 4, 1.0)
    vS = readseg(rd, lo, hi)
    if vS is None:
        return None
    AS = take(vS)
    del vS

    print("[full] W 1.0 s（第二次）")
    press(act, 0, 1.0)
    vW2 = readseg(rd, lo, hi)
    if vW2 is None:
        return None
    AW2 = take(vW2)
    del vW2

    print("[full] D 1.0 s")
    press(act, 2, 1.0)
    vD = readseg(rd, lo, hi)
    if vD is None:
        return None
    AD = take(vD)
    del vD

    dW, dS = AW1 - A0, AS - AW1
    dW2, dD = AW2 - AS, AD - AW2
    nW, nS = np.linalg.norm(dW, axis=1), np.linalg.norm(dS, axis=1)
    nW2, nD = np.linalg.norm(dW2, axis=1), np.linalg.norm(dD, axis=1)
    aWS, aWW, aWD = rowwise_ang(dW, dS), rowwise_ang(dW, dW2), rowwise_ang(dW, dD)

    # 全部候选落盘：之后调门限不用再跑一遍设备（一轮约 4 min）
    try:
        np.savez(CACHE.replace(".json", "_raw.npz"),
                 surv=surv, A0=A0, AW1=AW1, AS=AS, AW2=AW2, AD=AD,
                 lo=lo, hi=hi, pid=pid)
        print("[full] 原始候选已存 pos_self_raw.npz（%d 个）" % surv.size)
    except Exception as e:
        print("[full] 存 raw 失败: %s" % e)

    with np.errstate(invalid="ignore", divide="ignore"):
        flat = ((np.abs(dW[:, 1]) < FLAT) & (np.abs(dS[:, 1]) < FLAT)
                & (np.abs(dW2[:, 1]) < FLAT) & (np.abs(dD[:, 1]) < FLAT))
        mag_ok = ((nW >= 0.30) & (nW <= 8.0) & (nS >= 0.20) & (nS <= 8.0)
                  & (nW2 >= 0.20) & (nW2 <= 8.0) & (nD >= 0.15) & (nD <= 8.0))
        same = ((np.abs(nW - nS) / np.maximum(nW, nS) < 0.30)
                & (np.abs(nW - nW2) / np.maximum(nW, nW2) < 0.30))
        # 场地盒：敌人 (4.000,-2.009,2.796) 与我在同一块地板
        inbox = ((A0[:, 0] > BOX_X[0]) & (A0[:, 0] < BOX_X[1])
                 & (A0[:, 1] > BOX_Y[0]) & (A0[:, 1] < BOX_Y[1])
                 & (A0[:, 2] > BOX_Z[0]) & (A0[:, 2] < BOX_Z[1]))
        # 排除「基向量/四元数分量」：三个分量全是近整数（0/±1）
        allint = (np.abs(A0 - np.round(A0)) < 0.03).all(axis=1)
        ok = (flat & mag_ok & same & inbox & (~allint)
              & (aWS > 150.0) & (aWW < 15.0) & (aWD > 55.0) & (aWD < 125.0))
    ok = np.nan_to_num(ok.astype(np.float32)) > 0
    sel = np.nonzero(ok)[0]
    print("\n[full] 五门通过 %d 个" % sel.size)

    print("[full] 各门存活：")
    print("   有水平位移            %6d" % surv.size)
    print("   + 幅度合理            %6d" % int(np.nan_to_num((flat & mag_ok).astype(np.float32)).sum()))
    print("   + W/S 反平行(>150°)   %6d" % int(np.nan_to_num((flat & mag_ok & (aWS > 150)).astype(np.float32)).sum()))
    print("   + W 可重复(<15°)      %6d" % int(np.nan_to_num((flat & mag_ok & (aWS > 150) & (aWW < 15)).astype(np.float32)).sum()))
    print("   + W/D 正交(55~125°)   %6d" % int(np.nan_to_num((flat & mag_ok & (aWS > 150) & (aWW < 15) & (aWD > 55) & (aWD < 125)).astype(np.float32)).sum()))

    if sel.size == 0:
        # 打印最像的：反平行且可重复
        s2 = np.nonzero(np.nan_to_num((flat & mag_ok & (aWS > 145) & (aWW < 20)
                                       & (aWD > 40) & (aWD < 140)).astype(np.float32)) > 0)[0]
        print("\n  近似通过（W/S>145, W/W2<20, W/D 40~140）：%d 个" % s2.size)
        if s2.size:
            order = s2[np.argsort(aWW[s2])][:15]
            print("  %-18s  |dW|  |dS| |dW2|  |dD|  W/S   W/W2  W/D   y" % "地址")
            for i in order:
                print("  %#018x %5.2f %5.2f %5.2f %5.2f %6.1f %6.1f %6.1f %6.2f"
                      % (lo + int(surv[i]) * 4, nW[i], nS[i], nW2[i], nD[i],
                         aWS[i], aWW[i], aWD[i], A0[i][1]))
        json.dump(dict(pid=pid, seg=[hex(lo), hex(hi)], n_surv=int(surv.size),
                       n_sel=0, rows=[]),
                  open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        return None

    rows = []
    for i in sel:
        rows.append(dict(addr=lo + int(surv[i]) * 4,
                         p0=[round(float(v), 3) for v in A0[i]],
                         now=[round(float(v), 3) for v in AD[i]],
                         dW=[round(float(v), 3) for v in dW[i]],
                         dS=[round(float(v), 3) for v in dS[i]],
                         dW2=[round(float(v), 3) for v in dW2[i]],
                         dD=[round(float(v), 3) for v in dD[i]],
                         nW=round(float(nW[i]), 3), nS=round(float(nS[i]), 3),
                         nW2=round(float(nW2[i]), 3), nD=round(float(nD[i]), 3),
                         aWS=round(float(aWS[i]), 1), aWW=round(float(aWW[i]), 1),
                         aWD=round(float(aWD[i]), 1)))
    rows.sort(key=lambda r: (r["aWW"] + abs(r["aWS"] - 180.0) + abs(r["aWD"] - 90.0)
                             + 80 * abs(r["nW"] - r["nS"]) / max(r["nW"], r["nS"])
                             + 80 * abs(r["nW"] - r["nW2"]) / max(r["nW"], r["nW2"])))
    print("\n  %-18s  |dW|  |dS| |dW2|  |dD|  W/S   W/W2  W/D   初始坐标" % "地址")
    for r in rows[:15]:
        print("  %#018x %5.2f %5.2f %5.2f %5.2f %6.1f %6.1f %6.1f  %s"
              % (r["addr"], r["nW"], r["nS"], r["nW2"], r["nD"],
                 r["aWS"], r["aWW"], r["aWD"], tuple(r["p0"])))

    best = rows[0]
    a = best["addr"]
    print("\n[full] 选定 self = %#x" % a)
    print("       W1=%s  S=%s  W2=%s  D=%s"
          % (best["dW"], best["dS"], best["dW2"], best["dD"]))
    time.sleep(0.5)
    q = [r3(rd, a) for _ in range(3)]
    ok2 = all(x and max(abs(x[i] - q[0][i]) for i in range(3)) < 0.03 for x in q)
    print("       静置连读 3 次%s" % ("稳定" if ok2 else "不稳定 ⚠"))

    json.dump(dict(self_addr="%#x" % a, pos=best["now"], start=best["p0"],
                   dW=best["dW"], dS=best["dS"], dW2=best["dW2"], dD=best["dD"],
                   aWS=best["aWS"], aWW=best["aWW"], aWD=best["aWD"],
                   nW=best["nW"], nS=best["nS"], nW2=best["nW2"], nD=best["nD"],
                   stable=ok2, pid=pid, seg=[hex(lo), hex(hi)], t=time.time(),
                   n_surv=int(surv.size), rows=rows[:25]),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[full] 写入 %s" % CACHE)
    return best


def verify():
    if not os.path.exists(CACHE):
        print("先跑 py pos_full.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = _addr(d["self_addr"])
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[verify] self=%#x  记录 %s" % (a, tuple(d["pos"])))
    res = {}
    for nm, ix in (("W", 0), ("S", 4), ("A", 6), ("D", 2), ("W2", 0)):
        p0 = r3(rd, a)
        press(act, ix, 1.0)
        p1 = r3(rd, a)
        dd = d3(p0, p1)
        res[nm] = dd
        if dd:
            print("  %-2s d=(%+5.2f,%+5.2f,%+5.2f) |d|=%.2f  现在 %s"
                  % (nm, dd[0], dd[1], dd[2], mg(dd),
                     tuple(round(x, 2) for x in p1)))
        else:
            print("  %-2s 读失败" % nm)
    for x, y, w in (("W", "S", 180), ("A", "D", 180), ("W", "D", 90), ("W", "W2", 0)):
        if res.get(x) and res.get(y):
            print("  %s/%s 夹角 %.1f°（应 ≈%d°）" % (x, y, angv(res[x], res[y]), w))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-reset", action="store_true")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if a.verify:
        sys.exit(verify())
    run(not a.no_reset)
