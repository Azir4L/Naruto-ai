"""验证 `0x7da69ceb8108` 是否真的是奥义点（v20 唯一存活候选）。

判据（按严格程度递增）
====================
A. 邻居语义：读 ±64 字节，看周围是否像结构体字段（而非随机垃圾）
B. 因果：复位=4 / 替身=3 / 命中=4 / 无尽火力=4 / 关火力+替身=3
C. **静置不变性（最关键）**：不做任何事件，静置 15 s，值必须一点都不变。
   如果是 CD 计时器、动画状态、按钮高亮这类派生量，静置期间必然变动。
D. 与视觉逐拍对照：连续 20 拍（每拍 0.35 s）同时读内存与视觉，
   要求**每一拍都一致**。

用法
----
    py orb_verify2.py --probe          # A
    py orb_verify2.py --causal         # B
    py orb_verify2.py --idle 15        # C
    py orb_verify2.py --sync 20        # D
    py orb_verify2.py --all            # 全跑
"""
import argparse
import json
import os
import time

import numpy as np

import fastshot as F
import nrt_state as S
import panel as P
import relaunch as R

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models")
ADDR_FILE = os.path.join(MODELS, "orb_addr.json")
SUB_BTN = 4
DEFAULT = 0x7da69ceb8108


def addr():
    if os.path.exists(ADDR_FILE):
        try:
            d = json.load(open(ADDR_FILE, encoding="utf-8"))
            if d.get("addr"):
                return int(d["addr"], 16)
        except Exception:
            pass
    return DEFAULT


def save_addr(a):
    os.makedirs(MODELS, exist_ok=True)
    json.dump({"addr": "0x%x" % a}, open(ADDR_FILE, "w", encoding="utf-8"))


def rd1(a=None):
    rd = S.reader()
    a = a or addr()
    v = rd.read_i32([a])
    return v[0] if v else None


def rd_many(base, n):
    rd = S.reader()
    vals = rd.read_i32([base + i * 4 for i in range(n)])
    return vals


# ---------------------------------------------------------------- A 邻居

def probe(a=None):
    a = a or addr()
    print("[probe] 0x%x" % a)
    vals = rd_many(a - 64, 33)
    for i, v in enumerate(vals):
        off = -64 + i * 4
        mark = " ★" if off == 0 else ""
        fv = np.frombuffer(np.int32(v).tobytes(), dtype=np.float32)[0]
        print("   %+5d  0x%x  int=%-12d float=%.6g%s"
              % (off, a + off, v, fv, mark))
    # fighter 表对比
    rec = S.load()
    if rec:
        cur = rec["self_cur"]
        print("[probe] self_cur 0x%x  → 候选距 self_cur %+d 字节"
              % (cur, a - cur))
    return vals


# ---------------------------------------------------------------- B 因果

def causal(a=None, act=None):
    a = a or addr()
    import nrtnet
    own = act is None
    if own:
        act = nrtnet.ActClient()
    rows = []
    try:
        P.set_switch(P.SW_INF_FIRE, False)
        P.set_switch(P.SW_ENEMY_ATK, False)
        R.tap(*P.HUD_RESET, wait=1.4)
        rows.append(("复位", F.state()["orbs"], rd1(a)))

        for _ in range(6):
            P.set_switch(P.SW_ENEMY_ATK, True)
            R.tap(*P.CLOSE)
            time.sleep(0.35)
            before = F.state()["orbs"]
            t0 = time.time()
            while time.time() - t0 < 6.0:
                act.send("tap %d" % SUB_BTN)
                time.sleep(0.07)
                if F.state()["orbs"] < before:
                    break
            P.set_switch(P.SW_ENEMY_ATK, False)
            R.tap(*P.CLOSE)
            time.sleep(0.5)
            rows.append(("替身", F.state()["orbs"], rd1(a)))

            P.summon_enemy()
            time.sleep(0.45)
            base = S.read(validate=False, with_orbs=False)["opp"]["ratio"]
            act.send("tap 1")
            t0 = time.time()
            while time.time() - t0 < 1.8:
                q = S.read(validate=False, with_orbs=False)
                if q and (base - q["opp"]["ratio"]) > 0.0015:
                    break
                time.sleep(0.02)
            time.sleep(0.4)
            rows.append(("命中", F.state()["orbs"], rd1(a)))
            if F.state()["orbs"] != 4:
                break

        P.set_switch(P.SW_INF_FIRE, True)
        time.sleep(0.9)
        rows.append(("无尽火力开", F.state()["orbs"], rd1(a)))
        P.set_switch(P.SW_INF_FIRE, False)
        time.sleep(0.6)
        rows.append(("火力关", F.state()["orbs"], rd1(a)))
    finally:
        P.set_switch(P.SW_ENEMY_ATK, False)
        if own:
            act.close()

    print("\n  事件        视觉  内存   %s" % ("一致" if True else ""))
    bad = 0
    for ev, vis, mem in rows:
        ok = (mem == vis)
        bad += 0 if ok else 1
        print("  %-10s  %d      %-6s %s" % (ev, vis, mem, "OK" if ok else "X"))
    print("  => 因果一致 %d/%d" % (len(rows) - bad, len(rows)))
    return rows


# ---------------------------------------------------------------- C 静置

def idle(secs=15, a=None):
    a = a or addr()
    print("[idle] 静置 %.0f s，期间不做任何操作，看值是否变化" % secs)
    v0 = rd1(a)
    o0 = F.state()["orbs"]
    print("  起点 v=%s orbs=%d" % (v0, o0))
    t0 = time.time()
    changed = False
    n = 0
    while time.time() - t0 < secs:
        time.sleep(1.0)
        n += 1
        v = rd1(a)
        o = F.state()["orbs"]
        flag = "" if v == v0 else "  ← 变了"
        if v != v0:
            changed = True
        print("  %2d  v=%-6s orbs=%d%s" % (n, v, o, flag))
    print("  => %s" % ("静置期间值变化了（不是纯状态量）" if changed
                      else "静置 %.0f s 值完全不变（粘滞状态量）" % secs))
    return not changed


# ---------------------------------------------------------------- D 逐拍同步

def sync(n=20, gap=0.35, a=None):
    a = a or addr()
    print("[sync] %d 拍，每拍 %.2f s，同时读内存与视觉" % (n, gap))
    ok = 0
    bad = []
    for i in range(n):
        v = rd1(a)
        o = F.state()["orbs"]
        good = (v == o)
        ok += 1 if good else 0
        if not good:
            bad.append((i, o, v))
        print("  %2d  orbs=%d  mem=%-6s %s" % (i, o, v, "OK" if good else "X"))
        time.sleep(gap)
    print("  => %d/%d 一致" % (ok, n))
    if bad:
        print("  不一致：%s" % bad[:10])
    return ok, n


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--addr", default=None)
    ap.add_argument("--probe", action="store_true")
    ap.add_argument("--causal", action="store_true")
    ap.add_argument("--idle", type=float, default=0)
    ap.add_argument("--sync", type=int, default=0)
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()
    a = int(args.addr, 16) if args.addr else addr()

    if args.all:
        probe(a)
        causal(a)
        idle(15, a)
        sync(20, 0.35, a)
        return
    if args.probe:
        probe(a)
    if args.causal:
        causal(a)
    if args.idle:
        idle(args.idle, a)
    if args.sync:
        sync(args.sync, 0.35, a)


if __name__ == "__main__":
    main()
