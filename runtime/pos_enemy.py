"""pos_enemy.py —— 用「传送后必须是一个合法的站立坐标」筛出**真正的敌人 Transform**

为什么需要这一步
----------------
`(4.0, -2.0, 2.8)` 这个三元组在 192 MB 段里有 **365 个副本**（复位后的出生点常量遍地都是）。
`pos_val.py` / `pos_join.py` 都取「第一个命中」，但那多半是配置常量，不是活的 Transform。

真身有一个可算的指纹：
  · 复位后实际读到的是 **(4.000, -2.009, 2.796)**（有 6 位噪声，不是整数常量）
  · 点「改变敌人位置」后，它会变成 **另一个合法站立坐标**（y ∈ (-2.3, -1.7)，|x|<12，|z|<8）
  · 而配置常量要么不变，要么变成 (1.0,-0.04,-0.02) 这种归一化向量（y≈0）

所以判据是：**传送后 y 仍落在站立带内、且水平位置变了**。

用法
    py pos_enemy.py            # 定位 + 写 models/pos_field.json 的 opp_*
    py pos_enemy.py --show     # 只打印当前缓存
"""
import argparse
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import nrtread          # noqa: E402
import pos_near as N    # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "pos_field.json")
JOIN = os.path.join(HERE, "..", "models", "pos_join.json")
MAXB = 256 * 1024
SEG = (0x780dc0000000, 0x780dcc000000)
SPAWN = (4.0, -2.0, 2.8)
TOL = 0.05
YSTAND = (-2.35, -1.65)
BOX_X = (-12.0, 12.0)
BOX_Z = (-8.0, 8.0)

T_RESET = (1024, 88)


def rd3(rd, a):
    import struct
    try:
        b = rd.block_bin(a, 12)
    except Exception:
        return None
    return struct.unpack("<3f", b[:12]) if b and len(b) >= 12 else None


def readseg(rd, lo, hi):
    n = (hi - lo) // 4 * 4
    buf = bytearray(n)
    mv = memoryview(buf)
    cur = 0
    while cur < n:
        ln = min(MAXB, n - cur)
        try:
            b = rd.block_bin(lo + cur, ln)
        except Exception:
            return None
        if not b or len(b) != ln:
            return None
        mv[cur:cur + ln] = b
        cur += ln
    return np.frombuffer(buf, dtype="<f4")


def scan_spawn(rd, lo, hi, target=SPAWN, tol=TOL):
    a = readseg(rd, lo, hi)
    if a is None:
        return []
    x, y, z = a[:-2], a[1:-1], a[2:]
    with np.errstate(invalid="ignore"):
        m = ((np.abs(x - target[0]) <= tol) & (np.abs(y - target[1]) <= tol)
             & (np.abs(z - target[2]) <= tol))
    idx = np.nonzero(m)[0]
    out = []
    for i in idx:
        i = int(i)
        out.append((lo + i * 4, (float(a[i]), float(a[i + 1]), float(a[i + 2]))))
    return out


def plausible(v):
    if not v:
        return False
    if not all(x == x and abs(x) < 1e4 for x in v):
        return False
    return (YSTAND[0] < v[1] < YSTAND[1]
            and BOX_X[0] < v[0] < BOX_X[1]
            and BOX_Z[0] < v[2] < BOX_Z[1])


def moved(a, b, eps=0.30):
    return (abs(a[0] - b[0]) > eps) or (abs(a[2] - b[2]) > eps)


def main():
    import relaunch as R
    import panel as P
    rd = nrtread.open_reader()
    lo, hi = SEG
    print("[enemy] pid=%s  段 %#x-%#x (%.0f MB)" % (N.pid(), lo, hi,
                                                    (hi - lo) / 1048576.0))

    print("[enemy] 单击复位 → 敌人回出生点")
    R.tap(*T_RESET)
    time.sleep(1.8)

    cands = scan_spawn(rd, lo, hi)
    print("[enemy] 出生点附近候选 %d 个（tol %.2f）" % (len(cands), TOL))
    if not cands:
        print("[enemy] 复位后没有候选 → 敌人不在该段或还没回位")
        return 1

    # 连读两次，留下稳定的（排除正在播动画的中间值）
    stable = []
    for a, v in cands:
        v2 = rd3(rd, a)
        if v2 and max(abs(v2[i] - v[i]) for i in range(3)) < 0.02:
            stable.append((a, v2))
    print("[enemy] 连读稳定 %d 个" % len(stable))

    print("[enemy] 传送敌人（面板 → 改变敌人位置）")
    P.summon_enemy()
    time.sleep(1.2)

    print("\n  %-18s  %-28s ->" % ("地址", "复位后"))
    good = []
    for a, v in stable:
        w = rd3(rd, a)
        if w is None:
            continue
        ok = moved(v, w) and plausible(w)
        if ok:
            good.append((a, v, w))
            print("  %#018x (%7.3f,%7.3f,%7.3f) -> (%7.3f,%7.3f,%7.3f)  ★"
                  % (a, v[0], v[1], v[2], w[0], w[1], w[2]))
    print("[enemy] ★ 合法传送目标 %d 个" % len(good))

    if not good:
        print("\n[enemy] 没有候选变成合法站立坐标，全部前后值如下：")
        for a, v in stable[:40]:
            w = rd3(rd, a)
            print("  %#018x (%7.3f,%7.3f,%7.3f) -> (%s)"
                  % (a, v[0], v[1], v[2],
                     ", ".join("%7.3f" % x for x in w) if w else "读失败"))
        return 1

    # 传送两次：真身每次都会跟着我方位置变，常量/影子不会
    print("\n[enemy] 第二轮验证：走 W 1.2 s 后再传送一次")
    import nrtnet
    import nrt_stick as S
    act = nrtnet.ActClient()
    S.ensure(act, force=True)
    S.move_dir(act, 0, hold=1.2)
    time.sleep(0.5)
    P.summon_enemy()
    time.sleep(1.2)

    final = []
    for a, v, w1 in good:
        w2 = rd3(rd, a)
        if w2 is None:
            continue
        ok = plausible(w2) and moved(w1, w2, eps=0.25)
        print("  %#018x (%7.3f,%7.3f,%7.3f) -> (%7.3f,%7.3f,%7.3f)  %s"
              % (a, w1[0], w1[1], w1[2], w2[0], w2[1], w2[2],
                 "★两轮都跟" if ok else "只对一次"))
        if ok:
            final.append((a, w2))
    if not final:
        final = [(a, w2) for a, v, w1 in good
                 for w2 in [rd3(rd, a)] if plausible(w2)]

    if not final:
        return 1
    a, v = final[0]
    print("\n[enemy] ★ 选定敌人 Transform = %#x  当前 %s"
          % (a, tuple(round(x, 3) for x in v)))

    d = {}
    if os.path.exists(CACHE):
        try:
            d = json.load(open(CACHE, encoding="utf-8"))
        except Exception:
            d = {}
    d.update(opp_cur=hex(a), opp_t=hex(a),
             opp_pos=[round(x, 3) for x in v], pid=int(N.pid()), t=time.time())
    json.dump(d, open(CACHE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[enemy] 写入 %s" % CACHE)

    # 同时清掉旧的 self 缓存（基于错误锚点算出来的，必须作废）
    if os.path.exists(JOIN):
        os.remove(JOIN)
        print("[enemy] 已作废 %s" % JOIN)
    return 0


def show():
    d = json.load(open(CACHE, encoding="utf-8"))
    rd = nrtread.open_reader()
    a = int(d["opp_cur"], 16)
    print("opp_cur=%#x  缓存 %s  实时 %s" % (a, d.get("opp_pos"), rd3(rd, a)))
    s = d.get("self_cur")
    if s:
        print("self_cur=%s  实时 %s" % (s, rd3(rd, int(s, 16))))
    return 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--show", action="store_true")
    a = ap.parse_args()
    sys.exit(show() if a.show else main())
