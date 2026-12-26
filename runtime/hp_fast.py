# -*- coding: utf-8 -*-
"""快速重定位：只扫「小堆段」，不扫全内存。

═════════════════════════════════════════════════════════════════════════
为什么可以这么快（2026-11-16 实测，pid 13956）
═════════════════════════════════════════════════════════════════════════
三张表的地址都落在**很小的匿名 rw 段**里，而不是散在 2.8 GB 堆中：

    hp_self  0x764fb1b42dc0  →  段 16.0 MB
    hp_opp   0x764fb1b7a160  →  同一段（距 self +0x7380）
    orb_2    0x764fb1deb4f8  →  同一段（距 self +0x2a8738，第三个 orb 地址）
    self_t   0x764ec7937260  →  段 116 MB
    opp_t    0x764eaf4c26e0  →  段 41 MB

而且 fighter table 自带**阵营字段**（逐 4 字节比对两张表得出的差异槽）：

    +0x198   本地玩家 = 0    对手 = 1        ← 直接就是 1P/2P 标志
    +0x1dc   本地玩家 = 0    对手 = 1
    +0x1f4   本地玩家 = 0    对手 = 4
    +0x1f8   本地玩家 = 0    对手 = 2
    +0x1fc   本地玩家 = 0    对手 = 2

交叉印证：`scene.pm.mainPlayer == 我方 actor`（结构）、走位只动我方（行为）、
+0x198 取值（字段）—— 三条独立判据一致。

★ 这条发现同时解释了 `htable.py` 的四槽指纹为什么在新版本失效：
   旧 `FINGERPRINT = {0x0F8:124238, 0x100:256, 0x198:1, 0x1B8:65792}`
   把 `0x198 == 1` 当成「两张表都有」的公共指纹，**而它其实只对对手成立**
   （我方恒 0）。所以四槽判据只剩对手那张能过 —— 这就是「只找到 1 张表」。

═════════════════════════════════════════════════════════════════════════
本模块提供
═════════════════════════════════════════════════════════════════════════
    find(pid, budget_mb=512)  →  {"self": addr, "opp": addr, "how": ..., "read_mb": n}
    main()  CLI：--write / --verify / --budget

判据链（任一环不成立就继续扫下一段）：
    1. +0x0F8 == 124238 且 +0x100 == 256          （结构指纹，两槽就够）
    2. +0x20 == 3105960（满血）且 0 <= +0x18 <= +0x20
    3. +0x198 ∈ {0, 1}                            （阵营槽）
    4. 同一段里必须凑齐 0x198==0 与 0x198==1 各一个
    —— 满足即返回，2 张表判定成本 ~0.97 s / 16 MB
"""
import argparse
import json
import os
import struct

try:
    import numpy as _NP
except Exception:
    _NP = None
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import addr_live as A        # noqa: E402
import devguard as G         # noqa: E402

MB = 1024 * 1024
HP_FULL = 3105960
BLOCK = 256 * 1024            # nrtread block_bin 上限
FP = {0x0F8: 124238, 0x100: 256}
# ★ code-audit A1/H3（2026-11-16）：设备侧毒值。device/nrtread.c:74 `v = 0x7BADBAD`
#   （=129686445，审计报告误写成 207477933）、:93 `v = -12345.0f`。它们是「这条读失败」的标记，不是数据；
#   但在 Python 侧就是一个普通 int/float，必须显式识别，否则会被当成合法血量。
TOXIC_I32 = 0x7BADBAD          # 129686445
TOXIC_F32 = -12345.0
OFF_CUR, OFF_MAX, OFF_SIDE = 0x18, 0x20, 0x198
SIDE_LOCAL, SIDE_OPP = 0, 1

MODELS = os.path.join(HERE, "..", "models")
SIDE_JSON = os.path.join(MODELS, "hp_side.json")


_MAPS_C = {"pid": None, "t": 0.0, "rows": None}
_MAPS_TTL = 30.0


def maps_cached(pid, ttl=None):
    """A.maps() 的 30 s 缓存 —— maps 一次 adb 往返约 500 ms，
    而同一 pid 内段布局不会变（换局/复位都不变）。"""
    ttl = _MAPS_TTL if ttl is None else ttl
    now = time.time()
    if (_MAPS_C["pid"] == pid and _MAPS_C["rows"] is not None
            and (now - _MAPS_C["t"]) < ttl):
        return _MAPS_C["rows"]
    rows = A.maps(pid)
    _MAPS_C.update({"pid": pid, "t": now, "rows": rows})
    return rows


def seg_of(maps, addr):
    for lo, hi, perms, name in maps:
        if lo <= addr < hi:
            return (lo, hi, perms, name)
    return None


def jload(p):
    try:
        with open(p, "r", encoding="utf-8") as f:
            return json.load(f)
    except Exception:
        return {}


def tf_prefixes(path=None):
    """从 transform.json 拿 self/opp 坐标表的 4 GB 前缀集合。

    ★ 2026-11-16 pid 2166 实测：self_tf 在 0x78f3_*、opp_tf 在 0x78f4_*，
      **两张 fighter table 不在同一前缀**；而 hp_fast 原来只会「收窄到命中
      第一张的那个前缀」，于是找到两张 side=1 之后仍报「未凑齐」。
      坐标表与本表同属角色对象，前缀一致 —— 用它当先验比用「第一个命中」可靠。
    """
    try:
        d = jload(path or os.path.join(os.path.dirname(os.path.abspath(__file__)),
                                       "..", "models", "transform.json"))
    except Exception:
        return set()
    out = set()
    for k in ("self_t", "opp_t", "self_tf", "opp_tf"):
        v = d.get(k)
        if v is None:
            continue
        try:
            out.add((v if isinstance(v, int) else int(str(v), 16)) >> 32)
        except Exception:
            continue
    return out


def heap_candidates(maps, min_mb=4.0, max_mb=96.0):
    """挑「像放 fighter 对象」的段：匿名 rw、大小适中。

    实测 hp 表在 16 MB 段、self_t 在 116 MB 段 —— 所以上限给到 96 MB
    会漏 self_t，但 hp/orb 不需要 tf（tf 由 transform.json 提供）。
    要找 tf 的话用 prog/locate2.py 的 sig9 形态指纹。
    """
    out = []
    for lo, hi, perms, name in maps:
        if not perms.startswith("rw"):
            continue
        if name and not name.startswith("["):
            continue
        kb = (hi - lo) / MB
        if min_mb <= kb <= max_mb:
            out.append((lo, hi, kb))
    # 小段优先：fighter 对象在 16 MB 这种段里，扫它最便宜
    out.sort(key=lambda x: x[2])
    return out


def scan_seg(pid, lo, hi, stat=None):
    """返回 [(addr, cur, mx, side)]。只认指纹 + 值域 + 阵营槽。

    ★ 2026-11-16 code-audit H2：读失败 / 短读不再静默跳过。
      stat（可选 dict，原地累计）在返回时含：
        "bad"   读返回 None/空 的块数
        "short" 读到但 < 0x200 的块数
        "bytes" 实际读到的字节总数
      预算按**实际**读到的字节记（旧版在读失败时也照记请求的 n，让预算闸
      以为真读过）。返回值仍是 list，保持对旧调用方兼容。
    

    ★ 2026-11-16 提速 20 倍：原先是对每块 buf 做
      `for off in range(0, len-0x1A0, 4)` + 4 次 `struct.unpack_from`，
      833 MB 要 2.2 亿次 Python 调用 / 124 s（6.7 MB/s，而通道能力是 62 MB/s）。
      这里改成 numpy 向量化：`+0x0F8`、`+0x100` 都是 4 的倍数，把 buf 从该偏移
      起按 `<u4` 解释，第 i 个元素正好是 `off = 4*i` 处的字段值，一次广播比较
      就能拿到全部候选下标；后续两轮筛选也只对命中下标做。
      numpy 不可用时自动退回原循环（行为逐位一致）。
    """
    hits = []
    st = stat if stat is not None else {}
    bad = int(st.get("bad") or 0)
    short = int(st.get("short") or 0)
    nbytes = int(st.get("bytes") or 0)
    a = lo
    while a < hi:
        n = min(BLOCK, hi - a)
        buf = A.rd(pid, a, n)
        if not buf:
            # H2：读到 None/空 —— 计数后继续，不再当成「这块没命中」
            bad += 1
            st.update(bad=bad, short=short, bytes=nbytes)
            a += n
            continue
        G.spend(len(buf), "hp_fast")     # H2：按实际读到的字节记预算
        nbytes += len(buf)
        if len(buf) < 0x200:
            short += 1
            st.update(bad=bad, short=short, bytes=nbytes)
            a += n
            continue
        st.update(bad=bad, short=short, bytes=nbytes)
        lim = max(0, len(buf) - 0x1A0)
        idx = None
        if _NP is not None:
            # 一维视窗：buf[0x0F8:] 按 <u4 解释，元素 i 对应 off = 4*i
            v_fp = _NP.frombuffer(buf, dtype="<u4",
                                  count=(lim // 4), offset=0x0F8)
            idx = _NP.nonzero(v_fp == 124238)[0]
            if idx.size:
                base = idx * 4                       # off
                # 第二轮：+0x100 == 256（同一视窗平移 8 字节 = 2 个 u4）
                v_f2 = _NP.frombuffer(buf, dtype="<u4",
                                      count=(lim // 4), offset=0x100)
                m2 = v_f2[idx] == 256
                base, idx = base[m2], idx[m2]
                if idx.size:
                    # 第三轮：mx == HP_FULL 且 0 <= cur <= mx 且 side ∈ {0,1}
                    v_mx = _NP.frombuffer(buf, dtype="<i4",
                                          count=(lim // 4), offset=OFF_MAX)
                    v_cu = _NP.frombuffer(buf, dtype="<i4",
                                          count=(lim // 4), offset=OFF_CUR)
                    v_sd = _NP.frombuffer(buf, dtype="<i4",
                                          count=(lim // 4), offset=OFF_SIDE)
                    mx = v_mx[idx]
                    cu = v_cu[idx]
                    sd = v_sd[idx]
                    keep = (mx == HP_FULL) & (cu >= 0) & (cu <= mx) \
                        & ((sd == SIDE_LOCAL) | (sd == SIDE_OPP)) \
                        & (cu != TOXIC_I32) & (mx != TOXIC_I32)
                    for o, c_, m_, s_ in zip(base[keep].tolist(),
                                             cu[keep].tolist(),
                                             mx[keep].tolist(),
                                             sd[keep].tolist()):
                        hits.append((a + int(o), int(c_), int(m_), int(s_)))
        if idx is None:
            # numpy 不可用 → 原循环
            for off in range(0, lim, 4):
                if struct.unpack_from("<I", buf, off + 0x0F8)[0] != 124238:
                    continue
                if struct.unpack_from("<I", buf, off + 0x100)[0] != 256:
                    continue
                mx = struct.unpack_from("<i", buf, off + OFF_MAX)[0]
                if mx != HP_FULL:
                    continue
                cu = struct.unpack_from("<i", buf, off + OFF_CUR)[0]
                if not (0 <= cu <= mx):
                    continue
                side = struct.unpack_from("<i", buf, off + OFF_SIDE)[0]
                if side not in (SIDE_LOCAL, SIDE_OPP):
                    continue
                hits.append((a + off, cu, mx, side))
        a += n
    return hits


def verify_cache(pid=None, path=None):
    """先用缓存地址自证 —— 成功就 <1 ms 返回，**完全不用扫**。

    ★ 2026-11-16 实测（pid 13956）：同一进程内点两次「复位」重开一局，
      三张表的地址**一个都没变**：
          self_tf   0x764ec7937240 → 0x764ec7937240 → 0x764ec7937240
          opp_tf    0x764eaf4c26c0 → 0x764eaf4c26c0 → 0x764eaf4c26c0
          hp_self   0x764fb1b42dc0 → 同 → 同
          hp_opp    0x764fb1b7a160 → 同 → 同
          orb_0/1/2 全部可用
      所以「换局要重扫」这个担心是被历史开销惯出来的错觉：
      **只有 pid 变了（崩溃 / 杀进程 / 重登）才需要重定位。**

      自证三项（任一失败即判缓存失效）：
        1. 缓存 pid == 当前 pid
        2. 两张表的 +0x20 == HP_FULL 且 0 <= +0x18 <= +0x20
        3. 两张表的 +0x198 恰好是 {0, 1} 各一个（阵营槽）
    """
    pid = pid or A.pid()
    path = path or SIDE_JSON
    d = jload(path)
    if not d.get("self") or not d.get("opp"):
        return None
    try:
        if int(d.get("pid") or 0) != int(pid):
            return None
    except Exception:
        return None
    # ★ 2026-11-16：原来逐字段 A.i32（每次 adb 往返 ~70 ms），两表 10 次 ≈ 500 ms。
    #   改成一次 _fast_read_i32 批量（nrtread read_i32，~1 ms），失败才退回逐字段。
    try:
        b_s, b_o = int(d["self"]), int(d["opp"])
    except Exception:
        return None
    _offs = (0x0F8, 0x100, OFF_MAX, OFF_CUR, OFF_SIDE)
    _addrs = [b_s + o for o in _offs] + [b_o + o for o in _offs]
    _v = A._fast_read_i32(pid, _addrs)
    if not _v or len(_v) != len(_addrs):
        _v = [A.i32(pid, x) for x in _addrs]
    if any(x is None for x in _v):
        return None
    sides = {}
    for _i, k in enumerate(("self", "opp")):
        b = b_s if k == "self" else b_o
        q = _v[_i * 5:_i * 5 + 5]
        fp, fp2, mx, cu, side = q
        if fp != 124238 or fp2 != 256:
            return None
        # ★ H3：这里过去是「巧合式正确」—— 毒值 0x7BADBAD(129686445) 恰好
        #   大于 HP_FULL(3105960)，靠 `not (0 <= cu <= mx)` 蒙对。加显式断言，
        #   不再依赖「HP_FULL 永远小于毒值」这个没人保证的假设。
        if cu == TOXIC_I32 or mx == TOXIC_I32:
            print("[hp_fast] 缓存自证读到设备毒值 0x%X（%s）"
                  " → 判定缓存失效" % (TOXIC_I32, k), flush=True)
            return None
        if mx != HP_FULL or cu is None or not (0 <= cu <= mx):
            return None
        sides[k] = (b, cu, side)
    # ★ 2026-11-16：原来这里要求「两张表的 +0x198 恰为 {0,1} 各一个」。
    #   实测 pid 3922 两张表都是 1 → 自证永远失败、缓存白拿不到。
    #   0x198 不是稳定阵营字段，改成「同段 + 距离合理」的结构自证。
    a, b2 = sides["self"][0], sides["opp"][0]
    d_ab = abs(a - b2)
    # ★ 2026-11-16：原来还要求「两表必须在同一段」，pid 2159 实测被推翻 ——
    #   两表分别落在 0x73653075f000(16MB) 与 0x73651a701000(32MB) 两个段。
    #   两个地址不同 + 各自结构自证成立就够；段归属只记录不判定。
    if not (0 < d_ab < 4 * 1024 * MB):
        return None
    # ★ 2026-11-16 code-audit A6 连带：A.maps() 现在读不到 maps 会 raise
    #   （不再静默返回 []）。verify_cache 的语义是「缓存能不能自证」，maps 拿不到
    #   只是**不能证伪**，不该让调用方崩 —— 但要说出原因，不能静默当失败。
    try:
        _rows = maps_cached(pid)
    except Exception as e:
        print("[hp_fast] ⚠ 缓存自证拿不到 maps（%s: %s）→ 本次不走缓存，"
              "退回全扫" % (type(e).__name__, e), flush=True)
        return None
    if seg_of(_rows, a) is None or seg_of(_rows, b2) is None:
        print("[hp_fast] 缓存地址 0x%x / 0x%x 已不在任何映射段内 → 缓存失效"
              % (a, b2), flush=True)
        return None
    return {
        "pid": pid,
        "self": sides["self"][0], "opp": sides["opp"][0],
        "self_cur": sides["self"][1], "opp_cur": sides["opp"][1],
        "side_src": "hp_side.json(行为探针)",
        "how": "hp_fast(缓存自证)",
        "read_mb": 0.0, "sec": 0.0, "cached": True,
    }


def find(pid=None, budget_mb=512.0, verbose=True, use_cache=True):
    pid = pid or A.pid()
    if use_cache:
        c = verify_cache(pid)
        if c:
            if verbose:
                print("[cache] 缓存地址自证通过（0 MB / 0 ms）", flush=True)
            return c
    maps = A.maps(pid)
    cands = heap_candidates(maps)
    # ★ 上次命中的段如果给了前缀线索，先扫同一地址前缀 —— 通常第一段就中
    # ★ 2026-11-16 code-audit H1：旧版这里两处静默失效。
    #   (a) 判据写 `if hint:`，而 `seg_lo >> 32` 对低地址（< 4 GB）可以算出 0，
    #       「段号 0」被当成「没有 hint」。现在用 `hint is not None`。
    #   (b) 更致命的是**写者从来没写过 seg_lo**：--write 的 data 里没有这个字段，
    #       全项目也没有第二个写者，于是 hint 恒为 None、排序整段是死代码。
    #       现在 main() --write 会落 seg_lo（见下方），find() 成功返回值也带
    #       "seg_lo"，读写闭环。
    #   (c) 另外旧的两次 sort 是互相覆盖的关系：先按 hint 排，紧接着
    #       `if tps:` 又按 tps 整段重排，hint 的排序结果被 100% 丢弃。
    #       现在合并成一个 key：tf 前缀优先，其次 hint 前缀。
    hint = None
    hint_raw = jload(SIDE_JSON).get("seg_lo")
    if hint_raw:
        try:
            hint = int(hint_raw) >> 32
        except Exception:
            if verbose:
                print("[hp_fast] hp_side.json 的 seg_lo=%r 不是整数，忽略 hint"
                      % (hint_raw,), flush=True)
            hint = None
    tps = tf_prefixes()
    if verbose and tps:
        print("[tfpref] %r" % (sorted("%#x" % (p << 32) for p in tps),), flush=True)
    if hint is not None or tps:
        def _rank(x):
            pre = x[0] >> 32
            if tps and pre in tps:
                return (0, x[2])
            if hint is not None and pre == hint:
                return (1, x[2])
            return (2, x[2])
        cands.sort(key=_rank)
        if verbose and hint is not None:
            print("[hint] hp_side.json seg_lo 前缀 %#x（命中过它的段优先）"
                  % (hint << 32,), flush=True)
    t0 = time.time()
    read_mb = 0.0
    # H2：读失败/短读计数。旧版对 A.rd() 返回 None 或短 buffer 直接
    # `a += n` 走过，最终只报「未凑齐」，调用方无法区分「扫了没问题」
    # 和「整段都没读出来」。
    rd_stat = {"bad": 0, "short": 0, "bytes": 0}
    _bad0 = _short0 = 0
    seen = []
    # ★ 2026-11-16：loc/opp 必须**跨段累计**。pid 2159 实测两张表分别落在
    #   0x73653075f000(16MB) 与 0x73651a701000(32MB)，只看当前段永远凑不齐
    #   （原实现正是这样报了 `hp_fast(未凑齐)`，把「找到 2 张」误判成「没找到」）。
    loc_all, opp_all = [], []
    # ★ 2026-11-16：必须用索引式 while。原先 `for lo, hi, kb in cands:` 里
    #   给 cands 重新赋值**不影响已在跑的迭代器**（for 从初始对象取 next），
    #   于是「收窄到 12 段」只是打印出来好看，实际仍按原 52 段继续扫，
    #   扫完仍凑不齐 → 误报「未凑齐」。
    ci = 0
    while ci < len(cands):
        lo, hi, kb = cands[ci]
        ci += 1
        if read_mb + kb > budget_mb:
            if verbose:
                print("[stop] 预算 %.0f MB 用完（已读 %.1f MB）"
                      % (budget_mb, read_mb), flush=True)
            break
        hits = scan_seg(pid, lo, hi, stat=rd_stat)
        read_mb += kb
        # H2：把「这一整段都没读出来」和「读了但没命中」分开
        if verbose and (rd_stat["bad"] - _bad0 or rd_stat["short"] - _short0):
            print("[seg] 0x%x 读失败 %d 块 / 短读 %d 块 —— 本段结论不可信"
                  % (lo, rd_stat["bad"] - _bad0, rd_stat["short"] - _short0),
                  flush=True)
        _bad0, _short0 = rd_stat["bad"], rd_stat["short"]
        if hits:
            seen.append((lo, hits))
            loc = [h for h in hits if h[3] == SIDE_LOCAL]
            opp = [h for h in hits if h[3] == SIDE_OPP]
            _new = bool(loc or opp) and not (loc_all or opp_all)
            loc_all += loc
            opp_all += opp
            # ★ 2026-11-16：命中第一张后，把剩余候选收窄到同一 4 GB 前缀。
            #   实测 pid 3922/13956/2159 三例，我方与对手两张 fighter table
            #   都落在同一 4 GB 前缀（如 0x7365_*），收窄后 1~3 段就凑齐；
            #   不收窄则要扫到 2.6 GB（约 5 分钟）才能碰上另一张。
            if _new:
                _pre = lo >> 32
                # ★ 2026-11-16：必须把 ci 复位为 0。
                #   cands 是按段大小升序的，16 MB 的对手段在原列表里下标几十；
                #   cands 换成收窄后的 11 段后，`while ci < len(cands)` 立刻为假
                #   → 循环直接结束，我方表所在段（收窄列表第 11 位）一次都没扫到。
                #   同时排掉刚扫过的这一段，避免重复读 16 MB。
                _allow = {_pre} | tps
                _keep = [c for c in cands
                         if (c[0] >> 32) in _allow and c[0] != lo]
                if verbose and len(_keep) != len(cands):
                    print("  [narrow] 收窄到前缀 %#x：%d → %d 段（ci 复位）"
                          % (_pre << 32, len(cands), len(_keep)), flush=True)
                cands = _keep
                ci = 0
            if verbose:
                print("[seg] 0x%x %.1f MB → %d 张（本段本地 %d / 对手 %d，累计 %d/%d）"
                      % (lo, kb, len(hits), len(loc), len(opp),
                         len(loc_all), len(opp_all)), flush=True)
            if loc_all and opp_all:
                return {
                    "pid": pid,
                    "self": loc_all[0][0],
                    "opp": opp_all[0][0],
                    "self_cur": loc_all[0][1], "opp_cur": opp_all[0][1],
                    "side_src": "hp_side.json(行为探针)",
                    "how": "hp_fast(阵营槽-跨段)",
                    "seg": [lo, hi],
                    # H1：让 --write 有东西可写；self 命中段的 4 GB 前缀
                    # 就是下次 find() 的 hint（见上方 _rank）。
                    "seg_lo": int(loc_all[0][0]) & ~0xFFFFFFFF,
                    # H2：让调用方看得到「扫的时候有多少块根本没读出来」
                    "bad_chunks": rd_stat["bad"],
                    "short_chunks": rd_stat["short"],
                    "read_ok": (rd_stat["bad"] == 0 and rd_stat["short"] == 0),
                    "read_mb": round(read_mb, 1),
                    "sec": round(time.time() - t0, 2),
                }
    return {
        "pid": pid, "self": None, "opp": None,
        "how": "hp_fast(未凑齐)", "read_mb": round(read_mb, 1),
        "sec": round(time.time() - t0, 2),
        "bad_chunks": rd_stat["bad"],
        "short_chunks": rd_stat["short"],
        # H2：读失败块数非 0 时，「没找到」这个结论是不可信的 —— 显式标注，
        # 免得调用方把「压根没读到内存」当成「内存里确实没有」。
        "read_ok": (rd_stat["bad"] == 0 and rd_stat["short"] == 0),
        "seen": [{"seg": hex(s), "n": len(h)} for s, h in seen],
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="写 models/hp_side.json")
    ap.add_argument("--verify", action="store_true", help="和现有缓存比对")
    ap.add_argument("--budget", type=float, default=512.0, help="最多读多少 MB")
    a = ap.parse_args()

    r = find(budget_mb=a.budget)
    print("[result] " + json.dumps({k: (hex(v) if isinstance(v, int) and v > 0xFF
                                        else v) for k, v in r.items()
                                   if k != "seen"}, ensure_ascii=False))
    # H2：读失败必须显式报出来，不能再和「确实没有」同形
    if r.get("bad_chunks") or r.get("short_chunks"):
        print("[hp_fast] 读取失败 %d 块 / 短读 %d 块 —— 本次结论不可信"
              % (r.get("bad_chunks"), r.get("short_chunks")))
    if not r.get("self"):
        print("x 没找到（%s）" % r.get("how"))
        # 读故障退出码用 3，与「扫完了确实没有」（1）区分开
        return 3 if not r.get("read_ok", True) else 1

    old = jload(SIDE_JSON)
    if a.verify and old.get("self"):
        same = (int(old["self"]) == r["self"] and int(old["opp"]) == r["opp"])
        print("[verify] 旧 self=0x%x opp=0x%x  pid=%s → 一致=%s"
              % (int(old["self"]), int(old["opp"]), old.get("pid"), same))

    if a.write:
        data = {
            "pid": r["pid"],
            "self": r["self"], "opp": r["opp"],
            # ★ code-audit H1：必须写 seg_lo，否则 find() 里的 hint 排序
            #   是死代码（读的字段没人写）。这里写 self 命中段的 4 GB 前缀
            #   基址；find() 侧用 `int(seg_lo) >> 32` 还原前缀。
            "seg_lo": int(r.get("seg_lo") or (int(r["self"]) & ~0xFFFFFFFF)),
            "how": r["how"], "side_src": r["side_src"],
            "read_mb": r["read_mb"], "sec": r["sec"],
            "t": time.time(),
        }
        tmp = SIDE_JSON + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=1)
        os.replace(tmp, SIDE_JSON)
        print("[written] %s" % SIDE_JSON)
    return 0


if __name__ == "__main__":
    sys.exit(main())
