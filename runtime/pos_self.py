"""pos_self.py —— 我方世界坐标（整段快照 + 五重门）

性能
----
段级整段快照：176 MB / 256 KB 块 = 704 次 RPC ≈ 3 s。四个快照 ~12 s。
不再对 69 万个候选逐个 read3()（那是 20 分钟的量级）。

五重门（按强度递增，全部是必要条件）
  0. **静置稳定**：连读两次（间隔 0.45 s）差 < 0.02 —— 筛掉浮点中间结果
  1. **站立带**：y ∈ (-2.25,-1.80)（敌人实测 -2.009，同一块地板）
  2. **水平移动**：|dy| < 0.09（角色被摇杆驱动时不动 y）
  3. **同速**：|dW1| ≈ |dS| ≈ |dW2|，两两差 < 30%（8 向同速 = r 已取盘半径）
  4. **反平行**：W 与 S 夹角 > 150°
  5. **可重复**：W1 与 W2 夹角 < 15°（按两次同向同长，浮点垃圾不可能）
  6. **正交**：W1 与 D 夹角 55°~125°

其中 4+5+6 三条同时成立，等价于「这个浮点数确实被摇杆按方向线性驱动」。

用法
    py pos_self.py
    py pos_self.py --show
    py pos_self.py --verify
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

YBAND = (-2.25, -1.80)
XBAND = (-13.0, 13.0)
ZBAND = (-10.0, 10.0)
FLAT = 0.09
FREEZE = 0.02
OPP_T = (4.0, -2.0, 2.8)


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


def band(a):
    if a is None or a.size < 3:
        return np.zeros(0, dtype=np.int64)
    x, y, z = a[:-2], a[1:-1], a[2:]
    with np.errstate(invalid="ignore"):
        m = ((y > YBAND[0]) & (y < YBAND[1])
             & (x > XBAND[0]) & (x < XBAND[1])
             & (z > ZBAND[0]) & (z < ZBAND[1]))
    return np.nonzero(m)[0].astype(np.int64)


def trip(a, idx):
    return np.stack([a[idx], a[idx + 1], a[idx + 2]], axis=1).astype(np.float64)


def press(act, direction, hold=1.1, settle=0.35):
    S.move_dir(act, direction, hold=hold, settle=0.0)
    time.sleep(settle)


def _norm(v):
    return np.sqrt(np.einsum("ij,ij->i", v, v))


def _ang(a, b):
    na, nb = _norm(a), _norm(b)
    with np.errstate(invalid="ignore", divide="ignore"):
        c = np.einsum("ij,ij->i", a, b) / (na * nb)
    out = np.degrees(np.arccos(np.clip(c, -1.0, 1.0)))
    out[~np.isfinite(out)] = 180.0
    return out


def find():
    import relaunch as R
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    pid, segs = readsegs()
    print("[self] pid=%s  匿名 rw 大段 %d 个" % (pid, len(segs)))

    print("[self] 单击复位 …")
    R.tap(1024, 88)
    time.sleep(1.7)

    lo = hi = 0
    arr = None
    for sz, l, h in segs:
        t0 = time.time()
        a = readseg(rd, l, h)
        if a is None:
            print("   %#013x-%#013x 读失败" % (l, h))
            continue
        x, y, z = a[:-2], a[1:-1], a[2:]
        with np.errstate(invalid="ignore"):
            m = ((np.abs(x - OPP_T[0]) <= 0.06) & (np.abs(y - OPP_T[1]) <= 0.06)
                 & (np.abs(z - OPP_T[2]) <= 0.06))
        hit = np.nonzero(m)[0]
        print("   %#013x-%#013x %5.0f MB 敌人候选 %d  (%.1fs)"
              % (l, h, sz / 1048576.0, hit.size, time.time() - t0))
        if hit.size:
            lo, hi, arr = l, h, a
            i = int(hit[0])
            opp = lo + i * 4
            ov = (float(a[i]), float(a[i + 1]), float(a[i + 2]))
            print("[self] 敌人 = %#x (%.3f,%.3f,%.3f)" % (opp, ov[0], ov[1], ov[2]))
            f = {}
            if os.path.exists(FIELD):
                f = json.load(open(FIELD, encoding="utf-8"))
            f.update(opp_cur=hex(opp), opp_t=hex(opp),
                     opp_pos=[round(v, 3) for v in ov], pid=pid)
            json.dump(f, open(FIELD, "w", encoding="utf-8"),
                      ensure_ascii=False, indent=1)
            break
    if arr is None:
        print("[self] 没找到敌人（是否已复位到初始位？）")
        return None

    idx = band(arr)
    print("[self] 站立带候选 %d 个" % idx.size)
    if idx.size == 0:
        return None
    base = trip(arr, idx)

    def snap(tag):
        t0 = time.time()
        a = readseg(rd, lo, hi)
        if a is None:
            print("   [%s] 读失败" % tag)
            return None
        print("   [%s] %.1fs" % (tag, time.time() - t0))
        return trip(a, idx)

    print("\n[self] 静置判据（间隔 0.45s）")
    time.sleep(0.45)
    v0 = snap("idle")
    if v0 is None:
        return None
    frozen = np.max(np.abs(v0 - base), axis=1) < FREEZE
    print("[self] 静置不变 %d 个（从 %d）" % (int(frozen.sum()), idx.size))

    print("\n[self] 四键（W → S → W → D，每键 1.1s）")
    press(act, 0, 1.1)
    v1 = snap("W1")
    press(act, 4, 1.1)
    v2 = snap("S")
    press(act, 0, 1.1)
    v3 = snap("W2")
    press(act, 2, 1.1)
    v4 = snap("D")
    if any(v is None for v in (v1, v2, v3, v4)):
        return None

    dW1, dS, dW2, dD = v1 - v0, v2 - v1, v3 - v2, v4 - v3
    mW1, mS, mW2, mD = _norm(dW1), _norm(dS), _norm(dW2), _norm(dD)
    aWS = _ang(dW1, dS)
    aWW = _ang(dW1, dW2)
    aWD = _ang(dW1, dD)

    with np.errstate(invalid="ignore", divide="ignore"):
        ok = frozen.copy()
        ok &= (mW1 >= 0.25) & (mW1 <= 8.0)
        ok &= (mS >= 0.25) & (mS <= 8.0)
        ok &= (mW2 >= 0.25) & (mW2 <= 8.0)
        ok &= (mD >= 0.20) & (mD <= 8.0)
        ok &= np.abs(dW1[:, 1]) < FLAT
        ok &= np.abs(dS[:, 1]) < FLAT
        ok &= np.abs(dW2[:, 1]) < FLAT
        ok &= np.abs(dD[:, 1]) < FLAT
        ok &= np.abs(mW1 - mS) / np.maximum(mW1, mS) < 0.30
        ok &= np.abs(mW1 - mW2) / np.maximum(mW1, mW2) < 0.30
        ok &= aWS > 150.0
        ok &= aWW < 15.0
        ok &= (aWD > 55.0) & (aWD < 125.0)
    ok = np.nan_to_num(ok.astype(np.float32)) > 0
    sel = np.nonzero(ok)[0]
    print("[self] 五重门通过 %d 个" % sel.size)

    if sel.size == 0:
        # 逐级放宽，打印各门剩下多少，便于定位是哪一门过严
        steps = [
            ("站立带+静置", frozen),
            ("+W/S/D 都有位移", None),
        ]
        print("\n[self] 各门存活数：")
        g = frozen
        print("   静置不变                 %6d" % int(g.sum()))
        g2 = g & (mW1 >= 0.25) & (mW1 <= 8.0) & (mS >= 0.25) & (mS <= 8.0) & (mD >= 0.20) & (mD <= 8.0)
        print("   + 三键都有位移           %6d" % int(np.nan_to_num(g2.astype(np.float32)).sum()))
        g3 = g2 & (np.abs(dW1[:, 1]) < FLAT) & (np.abs(dS[:, 1]) < FLAT)
        print("   + 水平（|dy|<%.2f）       %6d" % (FLAT, int(np.nan_to_num(g3.astype(np.float32)).sum())))
        g4 = g3 & (aWS > 150.0)
        print("   + W/S 反平行(>150°)      %6d" % int(np.nan_to_num(g4.astype(np.float32)).sum()))
        g5 = g4 & (np.abs(mW1 - mS) / np.maximum(mW1, mS) < 0.30)
        print("   + W/S 同速(<30%%)         %6d" % int(np.nan_to_num(g5.astype(np.float32)).sum()))
        g6 = g5 & (aWW < 15.0)
        print("   + W 可重复(<15°)         %6d" % int(np.nan_to_num(g6.astype(np.float32)).sum()))
        g7 = g6 & (aWD > 55.0) & (aWD < 125.0)
        print("   + W/D 正交(55~125°)      %6d" % int(np.nan_to_num(g7.astype(np.float32)).sum()))
        # 反平行里最像的
        s2 = np.nonzero(np.nan_to_num((frozen & (aWS > 145.0) & (mW1 > 0.2) & (mS > 0.2)).astype(np.float32)) > 0)[0]
        if s2.size:
            s2 = s2[np.argsort(-aWS[s2])][:15]
            print("\n  仅「反平行>145°」%d 个，前 15：" % s2.size)
            print("  %-18s  |dW1| |dS| |dW2| |dD|  W/S   W/W2  W/D   y" % "地址")
            for i in s2:
                print("  %#018x %5.2f %5.2f %5.2f %5.2f %5.1f %5.1f %5.1f %6.2f"
                      % (lo + int(idx[i]) * 4, mW1[i], mS[i], mW2[i], mD[i],
                         aWS[i], aWW[i], aWD[i], v0[i][1]))
        json.dump(dict(pid=pid, seg=[hex(lo), hex(hi)], n_band=int(idx.size),
                       n_frozen=int(frozen.sum()), n_sel=0, rows=[]),
                  open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
        return None

    rows = []
    for i in sel:
        rows.append(dict(addr=lo + int(idx[i]) * 4,
                         pos=[round(float(v), 3) for v in v0[i]],
                         now=[round(float(v), 3) for v in v4[i]],
                         dW1=[round(float(v), 3) for v in dW1[i]],
                         dS=[round(float(v), 3) for v in dS[i]],
                         dW2=[round(float(v), 3) for v in dW2[i]],
                         dD=[round(float(v), 3) for v in dD[i]],
                         mW1=round(float(mW1[i]), 3), mS=round(float(mS[i]), 3),
                         mW2=round(float(mW2[i]), 3), mD=round(float(mD[i]), 3),
                         aWS=round(float(aWS[i]), 1), aWW=round(float(aWW[i]), 1),
                         aWD=round(float(aWD[i]), 1)))
    rows.sort(key=lambda r: (r["aWW"] + abs(r["aWS"] - 180.0)
                             + abs(r["aWD"] - 90.0)
                             + 100 * abs(r["mW1"] - r["mS"]) / max(r["mW1"], r["mS"])))
    print("\n  %-18s  |dW1| |dS| |dW2| |dD|  W/S   W/W2  W/D   起始坐标" % "地址")
    for r in rows[:15]:
        print("  %#018x %5.2f %5.2f %5.2f %5.2f %5.1f %5.1f %5.1f  %s"
              % (r["addr"], r["mW1"], r["mS"], r["mW2"], r["mD"],
                 r["aWS"], r["aWW"], r["aWD"], tuple(r["pos"])))

    best = rows[0]
    a = best["addr"]
    print("\n[self] 选定 self = %#x" % a)
    print("        W1=%s  S=%s  W2=%s  D=%s"
          % (best["dW1"], best["dS"], best["dW2"], best["dD"]))

    stable = True
    for _ in range(4):
        time.sleep(0.25)
        q = readseg(rd, lo, hi)
        if q is None:
            stable = False
            break
        k = (a - lo) // 4
        nv = np.array([q[k], q[k + 1], q[k + 2]], dtype=np.float64)
        if float(np.linalg.norm(nv - np.array(best["now"]))) > 0.06:
            stable = False
            break
    print("        静置连读 4 次%s" % ("稳定" if stable else "不稳定 ⚠"))

    json.dump(dict(self_addr="%#x" % a, pos=best["now"], start=best["pos"],
                   dW1=best["dW1"], dS=best["dS"], dW2=best["dW2"], dD=best["dD"],
                   aWS=best["aWS"], aWW=best["aWW"], aWD=best["aWD"],
                   mW1=best["mW1"], mS=best["mS"], mW2=best["mW2"], mD=best["mD"],
                   stable=stable, pid=pid, seg=[hex(lo), hex(hi)],
                   t=time.time(), rows=rows[:20]),
              open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=2)
    print("[self] 写入 %s" % CACHE)
    return best


def _read3(rd, a):
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def _d(a, b):
    return None if not (a and b) else tuple(b[i] - a[i] for i in range(3))


def _m(d):
    return math.sqrt(sum(v * v for v in d)) if d else 0.0


def _an(d1, d2):
    if not d1 or not d2 or _m(d1) < 1e-6 or _m(d2) < 1e-6:
        return 180.0
    c = sum(d1[i] * d2[i] for i in range(3)) / (_m(d1) * _m(d2))
    return math.degrees(math.acos(max(-1.0, min(1.0, c))))


def verify():
    if not os.path.exists(CACHE):
        print("先跑 py pos_self.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = _addr(d["self_addr"])
    rd = nrtread.open_reader()
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    print("[verify] self=%#x  记录 %s" % (a, tuple(d["pos"])))
    res = {}
    for nm, ix in (("W", 0), ("S", 4), ("A", 6), ("D", 2), ("W2", 0)):
        p0 = _read3(rd, a)
        press(act, ix, 1.1)
        p1 = _read3(rd, a)
        dd = _d(p0, p1)
        res[nm] = dd
        if dd:
            print("  %-2s (%6.2f,%6.2f,%6.2f) -> (%6.2f,%6.2f,%6.2f)  d=(%+5.2f,%+5.2f,%+5.2f) |d|=%.2f"
                  % (nm, p0[0], p0[1], p0[2], p1[0], p1[1], p1[2],
                     dd[0], dd[1], dd[2], _m(dd)))
        else:
            print("  %-2s 读失败" % nm)
    for x, y, want in (("W", "S", 180), ("A", "D", 180), ("W", "D", 90), ("W", "W2", 0)):
        if res.get(x) and res.get(y):
            print("  %s/%s 夹角 %.1f°（应 ≈%d°）" % (x, y, _an(res[x], res[y]), want))
    return 0


def show():
    if not os.path.exists(CACHE):
        print("先跑 py pos_self.py")
        return 1
    d = json.load(open(CACHE, encoding="utf-8"))
    a = _addr(d["self_addr"])
    rd = nrtread.open_reader()
    v = _read3(rd, a)
    print("self_addr=%#x  pid=%s  seg=%s" % (a, d.get("pid"), d.get("seg")))
    print("  记录 %s" % (tuple(d["pos"]),))
    print("  当前 %s" % ([round(x, 3) for x in v] if v else None))
    if v:
        dr = max(abs(v[i] - d["pos"][i]) for i in range(3))
        print("  %s (漂移 %.2f)" % ("地址仍有效" if dr < 0.6 else "已漂移，重跑", dr))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--verify", action="store_true")
    a = ap.parse_args()
    if a.show:
        sys.exit(show())
    if a.verify:
        sys.exit(verify())
    find()
