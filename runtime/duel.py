# -*- coding: utf-8 -*-
"""duel.py —— 单挑决斗场（实战 PVP）的运行时适配层。

和训练场的三个硬差别（2026-11-08 实测）：
  1. `htable.tables()` 内部会跑一次全内存 `--exact 3105960` 扫描（约 6 s）。
     实战里绝不能每 3 秒轮询它 —— 那是在活进程上连做十几次 2.5 GB 扫描。
     ★ 本模块只在进战斗那一刻扫一次（MAGIC: 每局最多 SCAN_MAX 次），之后只
       读两张表的 +0x18/+0x20（4 个 int32，0.5 ms）。
  2. 实战两条血条同色，`hp_bar.red_ratio` 分不出敌我 → 必须靠「谁掉血」判定侧别。
  3. 没有复位按钮；一局 3 分钟；输了要重新匹配。任何状态读取失败都要退化成
     「继续打」，不能卡住。

用法：
    py duel.py --probe         # 一次性：找表 + 判侧别（打一发，看谁掉）
    py duel.py --now           # 只读当前缓存的表（不扫描），打印血量
    py duel.py --watch 10      # 连续读 10 秒，0.5 s 一次
"""
from __future__ import annotations

import io
import json
import os
import struct
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import relaunch as R          # noqa: E402
import nrtread as NR          # noqa: E402
import nrt_state as S         # noqa: E402
import htable as HT           # noqa: E402

CACHE = os.path.join(HERE, "..", "models", "duel_tables.json")
SCAN_MAX = 2          # 每局最多几次全内存扫描
SCAN_COOL = 60.0      # 两次扫描之间至少隔这么多秒
HP_FULL = 3105960


# ---------------------------------------------------------------- 基础

def pid():
    return int(R.pid() or 0)


def reader(retry=3):
    last = None
    for i in range(retry):
        try:
            return NR.open_reader()
        except Exception as e:            # noqa: BLE001
            last = e
            try:
                NR.reset_reader()
            except Exception:
                pass
            time.sleep(1.2)
    raise last


def ensure_daemons():
    """崩溃/重启后 nrtread 会连不上 9703。返回 (ok, msg)。"""
    p = pid()
    if not p:
        return False, "游戏进程不在"
    try:
        rd = NR.open_reader()
        if int(rd.pid()) == p:
            return True, "reader ok pid=%d" % p
    except Exception as e:                # noqa: BLE001
        _ = e
    try:
        import arena as A
        A.restart_daemons(int(p))
        time.sleep(1.0)
        NR.reset_reader()
        rd = NR.open_reader()
        return True, "restarted, reader pid=%d" % int(rd.pid())
    except Exception as e:                # noqa: BLE001
        return False, "restart failed: %r" % (e,)


# ---------------------------------------------------------------- 表

def load_cache():
    try:
        d = json.load(io.open(CACHE, encoding="utf-8"))
    except Exception:
        return {}
    if int(d.get("pid") or 0) != pid():
        return {}
    return d


def save_cache(d):
    d = dict(d)
    d["pid"] = pid()
    d["t"] = time.time()
    io.open(CACHE, "w", encoding="utf-8").write(json.dumps(d, ensure_ascii=False, indent=1))


def find_tables(force=False):
    """找两张 fighter table。★ 每局最多 SCAN_MAX 次，且两次至少隔 SCAN_COOL 秒。"""
    c = load_cache()
    if c.get("tables") and not force:
        return [(int(t["base"], 16), t["cur"], t["max"]) for t in c["tables"]]
    st = c.get("scans") or {"n": 0, "t": 0.0}
    if int(st.get("n") or 0) >= SCAN_MAX and not force:
        return []
    if time.time() - float(st.get("t") or 0.0) < SCAN_COOL and not force:
        return []
    rd = reader()
    t0 = time.time()
    tb = HT.tables(rd, pid())            # ← 这里做全内存扫描，只准一次
    st = {"n": int(st.get("n") or 0) + 1, "t": time.time()}
    print("[duel] scan #%d  %.1fs  tables=%d" % (st["n"], time.time() - t0, len(tb)), flush=True)
    c = load_cache()
    c["scans"] = st
    if len(tb) >= 2:
        c["tables"] = [{"base": hex(b), "cur": cur, "max": m} for b, cur, m in tb[:2]]
        c["side"] = None
    save_cache(c)
    return tb[:2]


def read_raw(addr_cur, addr_max):
    rd = reader()
    v = rd.read_i32([addr_cur, addr_max])
    return int(v[0]), int(v[1])


def read_pair_fast(tb):
    """0.5 ms：四个 int32。tb = [(base, cur, max), (base, cur, max)]"""
    a = [(b + 0x18, b + 0x20) for b, _, _ in tb]
    rd = reader()
    v = rd.read_i32([a[0][0], a[0][1], a[1][0], a[1][1]])
    out = []
    for i in range(2):
        cur, m = int(v[i * 2]), int(v[i * 2 + 1])
        if not (0 <= cur <= HP_FULL) or m != HP_FULL:
            return None
        out.append((cur, m))
    return out


# ---------------------------------------------------------------- 侧别

def read_state(tb=None, once=False):
    tb = tb or find_tables()
    if len(tb) < 2:
        return None
    v = read_pair_fast(tb)
    if v is None:
        return None
    c = load_cache()
    side = c.get("side") or {}
    sf = int(side.get("self") or -1)
    of = int(side.get("opp") or -1)
    d = {"t": time.time(), "raw": v}
    if sf in (0, 1) and of in (0, 1) and sf != of:
        d["hp_self"] = v[sf][0] / float(HP_FULL)
        d["hp_opp"] = v[of][0] / float(HP_FULL)
        d["self_idx"], d["opp_idx"] = sf, of
    else:
        d["hp_self"] = d["hp_opp"] = None
    if once:
        d["tables"] = [hex(b) for b, _, _ in tb]
    return d


def decide_side(tb, act=None, tries=3):
    """打技能，看哪个 index 掉血 → 那就是对手。返回 (self_idx, opp_idx) 或 None。

    实战里没召唤，只能靠「朝对手方向放技能」。命中不了就退化成「谁掉血谁是敌人」
    的被动法（挨打时判定），所以本函数允许失败，失败时返回 None 继续打。
    """
    rd = reader()
    v0 = read_pair_fast(tb)
    if v0 is None:
        return None
    for k in range(tries):
        if act is not None:
            try:
                act.send("act1 10")       # 一技能，射程最长
            except Exception:
                pass
        time.sleep(1.6)
        v1 = read_pair_fast(tb)
        if v1 is None:
            continue
        dd = [v0[i][0] - v1[i][0] for i in range(2)]
        print("[duel] 探针 #%d  Δhp = %s" % (k, dd), flush=True)
        hit = [i for i in range(2) if dd[i] > 3000]
        if len(hit) == 1:
            of = hit[0]
            sf = 1 - of
            c = load_cache()
            c["side"] = {"self": sf, "opp": of}
            save_cache(c)
            print("[duel] 判定 self=#%d opp=#%d" % (sf, of), flush=True)
            return sf, of
        v0 = v1
    return None


def side_from_damage(tb):
    """被动判定：连续读两次，掉血的那个是「我方」（因为对手在打我）。返回 idx。"""
    v0 = read_pair_fast(tb)
    if v0 is None:
        return None
    time.sleep(1.5)
    v1 = read_pair_fast(tb)
    if v1 is None:
        return None
    dd = [v0[i][0] - v1[i][0] for i in range(2)]
    hit = [i for i in range(2) if dd[i] > 3000]
    if len(hit) == 1:
        sf = hit[0]
        of = 1 - sf
        c = load_cache()
        c["side"] = {"self": sf, "opp": of}
        save_cache(c)
        return sf, of
    return None


# ---------------------------------------------------------------- CLI

def main():
    a = sys.argv[1:]
    if "--probe" in a:
        ok, msg = ensure_daemons()
        print("[duel]", msg)
        if not ok:
            return 1
        tb = find_tables(force=True)
        print("[duel] tables =", [(hex(b), c) for b, c, _ in tb])
        if len(tb) < 2:
            print("[duel] 不到两张表：还没进战斗")
            return 2
        try:
            from nrtnet import ActClient
            act = ActClient()
        except Exception as e:            # noqa: BLE001
            print("[duel] ActClient 失败", repr(e))
            act = None
        r = decide_side(tb, act)
        if r is None:
            r = side_from_damage(tb)
        print("[duel] side =", r)
        print("[duel] state =", read_state())
    elif "--now" in a:
        print("[duel] state =", read_state())
    elif "--watch" in a:
        n = 10.0
        for i, x in enumerate(a):
            if x == "--watch" and i + 1 < len(a):
                n = float(a[i + 1])
        tb = find_tables()
        t0 = time.time()
        while time.time() - t0 < n:
            print("[duel]", read_state(tb))
            time.sleep(0.5)
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
