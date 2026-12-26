# -*- coding: utf-8 -*-
"""orb_reloc32.py —— 奥义点字段的「结构签名 + 单次跳变」重定位（v32，2026-12-11）

## 为什么有这一版

旧版 orb_locate.py 的做法是「全段扫 ==9 → 用面板让敌人攻击把点扣下去 → 回读 ==8
→ 复位回满 → 回读 ==9」，要靠替身/受击降点，慢且不稳。而且它假定 2.3 GB 匿名段。

v32 改用 orb_sig.py 已记录过的 32 字节结构签名做第一层过滤：

    +0   v        = orbs + 5      （5..9）
    +4   ..  +20  = 0             （5 个 int32 全 0）
    +24  ptr_lo
    +28  ptr_hi   = 堆段高 16 位  （本版本 0x7b51/0x7b52/0x7b53；旧版 0x7da7）

pid 16435 实测：2837.6 MB / 651 段 / 79.9 s → 6525 个签名命中。
之后只需一次真实跳变（长按奥义 4→0）：

    值等于「当前像素点数 + 5」的      → 696
    跳变后值等于「0 + 5」的           → 1

再开无尽火力推回 4 点，那 1 个跟着回到 9 → 确认。从 6525 一步收敛到 1。

## 与像素读的关系

像素读（runtime/orb_px.py，23x23 方块蓝通道均值）是真值来源，本模块只是
把「一次真实跳变」当探针。所以流程里必须先像素确认状态真的变了，再筛内存值。

## 用法

    import orb_reloc32 as O
    O.relocate()          # 全自动：复位 → 签名扫 → 4→0 → 0→4 收敛 → 落盘
    O.read()              # 读当前奥义点（走 orb_field.json 缓存，pid 不符则重定位）
    py orb_reloc32.py --locate
    py orb_reloc32.py --read
"""
import json
import os
import sys
import time

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

MODELS = os.path.join(HERE, "..", "models")
CACHE = os.path.join(MODELS, "orb_field.json")

OFFSET = 5
ORB_MAX = 4
VAL_LO, VAL_HI = OFFSET, OFFSET + ORB_MAX          # 5..9

# 结构签名里 +28 允许的堆段高 16 位：本版本 0x7b51/52/53，旧版 0x7da7，外加 0x7b50/54 兜底
HI_OK = (0x7b50, 0x7b51, 0x7b52, 0x7b53, 0x7b54, 0x7da7)
CHUNK = 256 * 1024
ULT_POS = (2042, 999)      # 长按放奥义的技能图标
ULT_HOLD_MS = 1200
RESET = (1024, 88)         # HUD 复位（整局重开，双方回到 2 点）
INF_FIRE = (629, 395)      # 练习面板「无尽火力」（先推到 4/0，再关掉仍保持 4）


# ------------------------------------------------------------------ 底层读取

def _ctx():
    """返回 (rd, pid)。统一入口，避免每个函数都 import 一遍。"""
    import nrtread
    import relaunch as R
    pid = R.pid()
    rd = nrtread.open_reader()
    rd.set_pid(pid)
    return rd, pid


def px_orbs():
    """像素读（真值）。返回 (self, opp)。"""
    import orb_px
    r = orb_px.read()
    return r.get("self"), r.get("opp")


# ------------------------------------------------------------------ 签名扫描

def sig_scan(rd, pid, verbose=True):
    """全 rw 段扫 32 字节结构签名，返回 uint64 地址数组。

    实测 pid 16435：651 段 / 2837.6 MB / 79.9 s → 6525 个。
    """
    import addr_live as A
    segs = A.all_rw_segs(pid, min_mb=0.25)
    total = sum(h - l for l, h in segs) / 1048576.0
    if verbose:
        print("[reloc32] pid=%s  %d 段 / %.1f MB" % (pid, len(segs), total), flush=True)
    hi_ok = np.array(sorted(HI_OK), dtype=np.int64)
    hits = []
    t0 = time.time()
    done = 0
    for i, (lo, hi) in enumerate(segs):
        ln = hi - lo
        off = 0
        while off < ln:
            n = min(CHUNK, ln - off)
            try:
                buf, _bad = rd.read_block(lo + off, n)
            except Exception:
                off += n
                continue
            m = len(buf) // 4 * 4
            if m >= 32:
                a = np.frombuffer(buf[:m], dtype="<i4")
                K = len(a) - 8
                if K > 0:
                    ok = (a[:K] >= VAL_LO) & (a[:K] <= VAL_HI)
                    for k in range(1, 6):
                        ok &= (a[k:k + K] == 0)
                    hi16 = a[7:7 + K].astype(np.int64) & 0xFFFF
                    ok &= np.isin(hi16, hi_ok)
                    idx = np.where(ok)[0]
                    if idx.size:
                        hits.append((lo + off) + idx.astype(np.uint64) * np.uint64(4))
            off += n
        done += ln
        if verbose and i % 150 == 0:
            print("   [%d/%d] %.0f/%.0f MB  sig=%d  %.0fs"
                  % (i + 1, len(segs), done / 1048576.0, total,
                     sum(len(h) for h in hits), time.time() - t0), flush=True)
    arr = np.concatenate(hits) if hits else np.zeros(0, np.uint64)
    if verbose:
        print("[reloc32] 签名命中 %d 个  %.1fs" % (len(arr), time.time() - t0), flush=True)
    return arr


# ------------------------------------------------------------------ 动作

def _long_press(pos, ms=ULT_HOLD_MS):
    import relaunch as R
    R.sh("input swipe %d %d %d %d %d" % (pos[0], pos[1], pos[0], pos[1], ms))


def _tap(pos, wait=1.0):
    import relaunch as R
    R.tap(pos[0], pos[1], wait=wait)


def _switch(pos, want, wait=0.8):
    import panel as P
    P.set_switch(pos, want)
    time.sleep(wait)


def _to_full(verbose=True):
    """把 self 推到 4 点。返回像素 self。"""
    s, _o = px_orbs()
    if s == 4:
        return 4
    if verbose:
        print("[reloc32] 当前 self=%r，先复位" % (s,), flush=True)
    _tap(RESET, 2.5)
    s, _o = px_orbs()
    if s == 4:
        return 4
    _switch(INF_FIRE, True, 1.2)
    s, _o = px_orbs()
    return s


# ------------------------------------------------------------------ 单次跳变收敛

def converge(rd, pid, cand, verbose=True):
    """用 4 → 0 → 4 一次真实跳变把签名池收敛到唯一地址。

    返回 (addr, trace)。失败返回 (None, trace)。
    """
    trace = {}
    s0 = _to_full(verbose=verbose)
    trace["s0"] = s0
    if s0 != 4:
        if verbose:
            print("[reloc32] !! 拿不到 4 点（当前 %r），中止" % (s0,), flush=True)
        return None, trace

    v0 = rd.read_i32([int(a) for a in cand])
    keep = [int(a) for a, v in zip(cand, v0) if v == 4 + OFFSET]
    trace["n_sig"] = int(len(cand))
    trace["n_v9"] = len(keep)
    if verbose:
        print("[reloc32] 签名 %d → 值==9（4 点）的 %d 个" % (len(cand), len(keep)), flush=True)
    if not keep:
        return None, trace

    # 无尽火力必须关掉，否则放奥义不扣点（用户 12-11 实测）
    _switch(INF_FIRE, False, 0.6)
    if px_orbs()[0] != 4:
        _switch(INF_FIRE, True, 1.0)
    s1 = px_orbs()[0]
    for attempt in range(3):
        if s1 == 0:
            break
        _long_press(ULT_POS)
        time.sleep(1.4)
        s1 = px_orbs()[0]
    trace["s1"] = s1
    if verbose:
        print("[reloc32] 放奥义后像素 self=%r" % (s1,), flush=True)
    if s1 != 0:
        return None, trace

    v1 = rd.read_i32(keep)
    keep1 = [a for a, v in zip(keep, v1) if v == 0 + OFFSET]
    trace["n_v5"] = len(keep1)
    if verbose:
        print("[reloc32] 值==5（0 点）的剩 %d 个" % len(keep1), flush=True)
    if not keep1:
        return None, trace

    _switch(INF_FIRE, True, 1.2)
    s2 = px_orbs()[0]
    trace["s2"] = s2
    v2 = rd.read_i32(keep1)
    good = [a for a, v in zip(keep1, v2) if v == 4 + OFFSET]
    trace["n_final"] = len(good)
    if verbose:
        print("[reloc32] 推回 4 点后值==9 的：%d 个" % len(good), flush=True)
    if not good:
        return None, trace
    return good[0], trace


def _save(addr, pid, trace):
    try:
        os.makedirs(MODELS, exist_ok=True)
        with open(CACHE, "w", encoding="utf-8") as f:
            json.dump({"pid": int(pid), "offset": OFFSET,
                       "addrs": ["0x%x" % int(addr)], "ts": time.time(),
                       "how": "sig32(5..9,+4..+20=0,+28=heap_hi16) + 4->0->4",
                       "trace": trace}, f, indent=1)
    except Exception as e:
        print("[reloc32] 写缓存失败：%r" % (e,), flush=True)


# ------------------------------------------------------------------ 对外 API

def relocate(verbose=True):
    """全自动重定位。返回地址（int）或 None。"""
    rd, pid = _ctx()
    if verbose:
        s, o = px_orbs()
        print("[reloc32] pid=%s  像素 self=%r opp=%r" % (pid, s, o), flush=True)
    cand = sig_scan(rd, pid, verbose=verbose)
    if not len(cand):
        if verbose:
            print("[reloc32] !! 签名扫描 0 命中，结构变了？", flush=True)
        return None
    addr, trace = converge(rd, pid, cand, verbose=verbose)
    if addr is None:
        if verbose:
            print("[reloc32] !! 收敛失败 trace=%r" % (trace,), flush=True)
        return None
    _save(addr, pid, trace)
    if verbose:
        print("[reloc32] ★ 奥义点字段 = 0x%x  (pid %s)" % (addr, pid), flush=True)
    return addr


def _cached(pid):
    try:
        with open(CACHE, encoding="utf-8") as f:
            d = json.load(f)
        if str(d.get("pid")) != str(pid):
            return None
        addrs = [int(x, 16) for x in d.get("addrs", [])]
        return addrs[0] if addrs else None
    except Exception:
        return None


def read(force=False, verbose=False):
    """读当前奥义点 0..4；读不到返回 None。缓存 pid 不符时自动重定位。"""
    rd, pid = _ctx()
    addr = None if force else _cached(pid)
    if addr is None:
        addr = relocate(verbose=verbose)
        if addr is None:
            return None
    v = rd.read_i32([addr])[0]
    n = v - OFFSET
    if n < 0 or n > ORB_MAX:
        if verbose:
            print("[reloc32] 值 %d 越界，重定位" % v, flush=True)
        addr = relocate(verbose=verbose)
        if addr is None:
            return None
        v = rd.read_i32([addr])[0]
        n = v - OFFSET
        if n < 0 or n > ORB_MAX:
            return None
    return n


def main():
    if "--read" in sys.argv:
        print(read(verbose=True))
        return
    t0 = time.time()
    a = relocate(verbose=True)
    print("[reloc32] 总耗时 %.1fs" % (time.time() - t0))
    if a is not None:
        for _ in range(3):
            print("   read() = %r" % (read(),))
            time.sleep(0.2)


if __name__ == "__main__":
    main()
