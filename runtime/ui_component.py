# -*- coding: utf-8 -*-
"""ui_component.py —— 从**游戏本体内存**读技能 CD 的 UI 子精灵层真值

不用视觉、不用像素。链路（2026-11-15 实机打通）：

    PlayerModel 指针 pm
      → 扫 rw 段找它，反推 base = hit - 0x258
      → 校验 base+0x258 == pm 且 +0x38..0x80 十槽有效
      → BattleUISkillComponent（ss1..ss10，主技能槽）
      → 独立 SpellSlot（isItemSkill=1，通灵/密卷槽，不在 ss 数组里）

    SpellSlot
      +0x18 cooldownHandle (SpellCooldown)
      +0x20 skillModel → 运行时 actionID @ +0x20 → aid_slot_map() 归槽
      +0x28 itemSkill  → +0x18 iid / +0x30 SkillGroup → +0x30 aid 归槽
      +0x30 _enableTouch   +0x31 isItemSkill
      +0x44 isCD           ← ★ 技能不可用的游戏本体判定
      +0x48 isCDTimeEscape ← 已过 CD 秒数（float，随 clock 线性递增）
    SpellCooldown
      +0x18 iconSprite   → UISprite.mIsGray@0x160（★ 灰置）
      +0x28 cooldownSprite → mFillAmount@0x178
      +0x30 cooldownLabel  → UILabel.mText@0x168（★ CD 数字）
      +0x38/+0x40 spellPointsSprite[] / spellPointsGraySprite[]
      +0x60 initUseTimes   +0x78 IsOnCooldown（实测恒 0，不作判据）
      +0x100/+0x108 SkillEpComponent → m_maxCount@0x40 / m_currCount@0x44
                                        （★ 充能点，curr=0 → 不可用）

★ 老板 20:44 三问的判定（同时解决问题 1/2）：
    usable = (isCD@0x44 == 0)
         and (iconSprite.mIsGray@0x160 == 0)
         and (_enableTouch@0x30 != 0)
         and (charge_max <= 0 or charge_curr > 0)
  实机：ss2/ss3/ss4 isCD=1、ss3/ss4 icon.gray=1、充能槽 ep max=2 curr=0。
  SpellCooldown.IsOnCooldown@0x78 恒 0 —— 之前误用该字段导致面板显示「就绪」。

★ 为什么 klass 枚举会失败：BattleUISkillComponent 运行时 klass =
  0x718a3292f120，按类名字符串反查只得 0x718a21bbff90（多个 klass）。
  本模块用 PlayerModel 锚点 + 字段结构校验，不按 klass 找组件。

一次性定位： py -3.15 runtime/_ui_component_locate.py
运行时读取： import ui_component as UC; UC.read(rd, st)
"""
import os, sys, json, time, struct
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import panel_stats as PS

CACHE = os.path.join(HERE, "..", "models", "ui_component_cache.json")

LAB_TEXT = 0x168       # UILabel.mText
LAB_PROC = 0x220       # UILabel.mProcessedText
SPR_GRAY = 0x160       # UISprite.mIsGray
SPR_FILL = 0x178       # UISprite.mFillAmount
EP_OFFS = (0x100, 0x108)


# ★★★ code-audit U5/P1#20（2026-11-16）：四个低层读函数原来全是
#   try: ... except Exception: return 0 / None。三处静默失效：
#     ① _q8 失败返回 0，于是「读失败」与「这一格真的是 0」不可区分 ——
#        而 0 在本模块里含义是「空指针」，会一路走「槽位为空」的分支。
#     ② read_block() 返回 (buf, bad)，失败块被 0xFF 填充 ⇒
#        _q8 读到 0xFFFFFFFFFFFFFFFF（一个合法 u64）、_i4 读到 -1、
#        _b1 读到 255 —— 全部看起来像正常数据，bad 被丢弃了。
#     ③ 地址非法（a + o == 0）也走同一条「读到 0」路径。
#   现在统一：读不到 ⇒ None，并且先判地址、再判 bad。0 只表示真的读到 0。
_READ_STAT = {"n": 0, "bad": 0, "why": None, "t": 0.0}


def read_stat():
    """低层读失败统计：{"n":失败次数, "bad":坏块累计, "why":最近原因}。"""
    return dict(_READ_STAT)


def _note_read_fail(a, o, why):
    _READ_STAT["n"] += 1
    _READ_STAT["why"] = why
    _now = time.time()
    if _READ_STAT["n"] == 1 or (_now - _READ_STAT["t"]) > 30.0:
        _READ_STAT["t"] = _now
        print("[ui] ⚠ 读 %#x(+%#x) 失败：%s（累计 %d 次）"
              % (int(a), int(o), why, _READ_STAT["n"]), flush=True)


def _rb(rd, a, o, n):
    """读 n 字节；失败返回 None（不再返回 0 或 0xFF 填充的假数据）。"""
    if not a or a < 0x1000:
        _note_read_fail(a or 0, o, "地址非法（%#x）" % (a or 0))
        return None
    try:
        buf, bad = rd.read_block(a + o, n)
    except Exception as e:
        _note_read_fail(a, o, "%s: %s" % (type(e).__name__, e))
        return None
    if not buf or len(buf) < n:
        _note_read_fail(a, o, "短读 %d/%d" % (len(buf or b""), n))
        return None
    if bad:
        _READ_STAT["bad"] += bad
        _note_read_fail(a, o, "%d 块读失败（已填 0xFF，不可当数据）" % bad)
        return None
    return buf


def _q8(rd, a, o):
    """u64；读不到 → None（★ U5：旧版返回 0，与「真的读到 0」同形）。"""
    b = _rb(rd, a, o, 8)
    if b is None:
        return None
    return struct.unpack_from("<Q", b, 0)[0]


def _i4(rd, a, o):
    b = _rb(rd, a, o, 4)
    if b is None:
        return None
    return struct.unpack_from("<i", b, 0)[0]


def _b1(rd, a, o):
    b = _rb(rd, a, o, 1)
    if b is None:
        return None
    return b[0]


def _f4(rd, a, o):
    b = _rb(rd, a, o, 4)
    if b is None:
        return None
    return round(struct.unpack_from("<f", b, 0)[0], 4)


def _s(rd, p):
    return PS._read_il2cpp_string(rd, p, 40)


def _pm(rd, st):
    actor = ((st.get("self") or {}).get("actor") or 0)
    return _q8(rd, actor, PS.ACTOR_MODEL)


def _validate(rd, base, pm):
    """结构校验：pm@0x258 精确匹配 + 组件/槽/cooldownHandle 的 obj+0
    必须是 il2cpp META 区 klass + 槽里 cooldownSprite/cooldownLabel 有效。

    ★ 只校验「十槽指针有效」会误命中别的结构（实测新一局找到
      base=0x71896fe597f8，槽内容全是垃圾）。
    """
    # ★ U1：三态返回，(lo, hi, why)。why 非 ok/cache 时 _meta_range 已经打过日志，
    #   这里只需要明确「这次校验是因为拿不到元数据段才放弃」。
    META_LO, META_HI, _mwhy = _meta_range(rd)
    if not (META_LO and META_HI):
        return 0
    # ★ U5 连带：_q8 现在读不到返回 None（不再是 0），这里必须显式判 None，
    #   否则 `None != pm` 会把「读失败」当成「不匹配」，两者继续同形。
    _pm_got = _q8(rd, base, 0x258) if PS._is_ptr(base or 0) else None
    if _pm_got is None:
        _note_read_fail(base or 0, 0x258, "base 不可读或地址非法")
        return 0
    if _pm_got != pm:
        return 0
    k0 = _q8(rd, base, 0)
    if k0 is None:
        _note_read_fail(base, 0, "klass 读不到")
        return 0
    if not (META_LO <= k0 < META_HI):
        return 0
    good = 0
    for i in range(10):
        s = _q8(rd, base, 0x38 + 8 * i)
        if not PS._is_ptr(s or 0):
            continue
        ks = _q8(rd, s, 0)                     # SpellSlot.klass
        if ks is None or not (META_LO <= ks < META_HI):
            continue
        ch = _q8(rd, s, 0x18)
        if not PS._is_ptr(ch or 0):
            continue
        kc = _q8(rd, ch, 0)                    # SpellCooldown.klass
        if kc is None or not (META_LO <= kc < META_HI):
            continue
        if PS._is_ptr(_q8(rd, ch, 0x28) or 0) and \
           PS._is_ptr(_q8(rd, ch, 0x30) or 0):
            good += 1
    return good


def locate(rd, st, sec=90.0, max_mb=1500.0, verbose=True):
    """一次性定位 BattleUISkillComponent + 独立道具槽，写缓存。"""
    import addr_live as A
    pid = rd.pid()
    pm = _pm(rd, st)
    if not PS._is_ptr(pm or 0):
        return None
    # ★ U2：返回 (segs, n_rw)；segs 为空时 _rw_segs 已经打过「rw 段数为 0」，
    #   这里再补一句「本次 locate 根本没扫」，让上层日志能一眼区分。
    segs, _n_rw = _rw_segs(rd, min_mb=0.25, max_mb=512.0, tag="locate: ")
    if not segs:
        print("[locate] ⚠ rw 段数为 0 —— 本次扫描没有发生（0 段 × 0 字节），"
              "不是「扫完没命中」；不会再打印「未找到有效组件」以外的结论。",
              flush=True)
        return None
    segs.sort(key=lambda x: x[1] - x[0])
    t0 = time.time()
    nread = 0
    target = np.array([pm], dtype="<u8")
    hits = []
    nbad = [0, None]        # [坏块数, 首个异常描述] —— ★ U2 连带
    for lo, hi in segs:
        for off in range(0, hi - lo, 256 * 1024):
            if time.time() - t0 > sec or nread / 1048576.0 > max_mb:
                break
            n = min(256 * 1024, hi - lo - off)
            try:
                b = rd.block_bin(lo + off, n)
            except Exception as e:
                # ★ 旧代码 `except Exception: continue` —— 读失败的块被静默跳过，
                #   最后的「pm 命中 N 处」看不出少读了几个块，于是
                #   「扫了但没命中」与「有一半块根本没读到」永远同形。
                nbad[0] += 1
                if nbad[1] is None:
                    nbad[1] = "%s: %s" % (type(e).__name__, e)
                continue
            nread += len(b)
            arr = np.frombuffer(b[:len(b) // 8 * 8], dtype="<u8")
            for i in np.nonzero(arr == target)[0]:
                h = lo + off + int(i) * 8
                if (h - 0x258) & 7 == 0:
                    hits.append(h - 0x258)
            time.sleep(0.001)
        if time.time() - t0 > sec or nread / 1048576.0 > max_mb:
            break
    if nbad[0]:
        print("[locate] ⚠ 有 %d 个 256KB 块读失败被跳过（首个：%s）—— 命中的 %d 处"
              "只覆盖成功读到的 %.0fMB，别把「少读」当成「没扫到」"
              % (nbad[0], nbad[1], len(hits), nread / 1048576.0), flush=True)
    if verbose:
        print("[locate] %.0fMB / %.1fs  pm 命中 %d 处（坏块 %d）" %
              (nread / 1048576.0, time.time() - t0, len(hits), nbad[0]),
              flush=True)
    best, best_n = None, 0
    for base in hits:
        n = _validate(rd, base, pm)
        if n > best_n:
            best, best_n = base, n
    if best is None or best_n < 6:
        if verbose:
            print("[locate] 未找到有效组件", flush=True)
        return None
    extra = locate_extra_slots(rd, best, sec=75.0, verbose=verbose)
    with open(CACHE, "w", encoding="utf-8") as f:
        json.dump({"pid": pid, "pm": "%#x" % pm, "base": "%#x" % best,
                   "slots_ok": best_n, "extra_slots": ["%#x" % x for x in extra],
                   "t": time.time()}, f, ensure_ascii=False, indent=1)
    if verbose:
        print("[locate] base=%#x slots_ok=%d extra=%d -> %s" %
              (best, best_n, len(extra), CACHE), flush=True)
    return best


def locate_extra_slots(rd, base, sec=75.0, max_mb=1200.0, verbose=True):
    """找 BattleUISkillComponent.ss 之外的独立 SpellSlot（通灵/密卷）。

    从已知 ss1 实例读**真实** SpellSlot klass，扫同类实例，
    筛 isItemSkill@0x31==1 且 itemSkill@0x28 有效的那些。
    """
    import addr_live as A
    ss1 = _q8(rd, base, 0x38)
    if not PS._is_ptr(ss1 or 0):
        # ★ U3/P1#21 连带：这里原来直接 return []，与「扫完了真没有额外槽」
        #   同形。读不到 ss1 说明 base 这一份组件本身是坏的，必须出声。
        print("[ui] ⚠ locate_extra_slots(base=%#x)：ss1 读不到（%r）→ 额外槽判定"
              "不可信，按空返回" % (base or 0, ss1), flush=True)
        return []
    klass = _q8(rd, ss1, 0)
    if not PS._is_ptr(klass or 0):
        print("[ui] ⚠ locate_extra_slots(base=%#x)：ss1=%#x 的 klass 读不到（%r）"
              " → 额外槽判定不可信，按空返回" % (base or 0, ss1 or 0, klass),
              flush=True)
        return []
    segs, _n_rw = _rw_segs(rd, min_mb=0.0625, max_mb=512.0,
                           tag="locate_extra_slots: ")
    if not segs:
        print("[ui] ⚠ locate_extra_slots(base=%#x)：rw 段数为 0 → 额外槽扫描没有"
              "发生，按空返回（不是「确实没有额外槽」）" % (base or 0), flush=True)
        return []
    segs.sort(key=lambda x: x[1] - x[0])
    t0 = time.time()
    nread = 0
    kv = np.array([klass], dtype="<u8")
    found = []
    nbad = [0, None]        # ★ U2 连带，同 locate
    for lo, hi in segs:
        for off in range(0, hi - lo, 256 * 1024):
            if time.time() - t0 > sec or nread / 1048576.0 > max_mb:
                break
            n = min(256 * 1024, hi - lo - off)
            try:
                b = rd.block_bin(lo + off, n)
            except Exception as e:
                nbad[0] += 1
                if nbad[1] is None:
                    nbad[1] = "%s: %s" % (type(e).__name__, e)
                continue
            nread += len(b)
            arr = np.frombuffer(b[:len(b) // 8 * 8], dtype="<u8")
            for i in np.nonzero(arr == kv)[0]:
                p = lo + off + int(i) * 8
                if p & 7 == 0:
                    found.append(p)
            time.sleep(0.0008)
        if time.time() - t0 > sec or nread / 1048576.0 > max_mb:
            break
    # 主 ss 数组里的不要重复；并限定在它附近（同一批分配的槽）
    main = set()
    for i in range(10):
        s = _q8(rd, base, 0x38 + 8 * i)
        if PS._is_ptr(s or 0):
            main.add(s)
    lo, hi = (min(main) - 0x2000, max(main) + 0x8000) if main else (0, 1 << 64)

    # 批量筛：isItemSkill / itemSkill / skillModel.actionID
    B = PS.Batch(rd)
    for p in found:
        B.i32(p + 0x31)
        B.i64(p + 0x28)       # itemSkill
        B.i64(p + 0x20)       # skillModel
    if found and not B.flush():
        print("[ui] ⚠ locate_extra_slots(base=%#x)：%d 个候选槽的筛选字段批量读失败"
              " → 本次按 0 个额外槽返回（这是「读不到」，不是「没有额外槽」）"
              % (base or 0, len(found)), flush=True)
        return []
    out = []
    for p in found:
        if p in main or not (lo <= p <= hi):
            continue
        isit = B.get_i32(p + 0x31)
        isk = B.get_ptr(p + 0x28)
        sk = B.get_ptr(p + 0x20)
        # ① 通灵/密卷：isItemSkill=1 且 itemSkill 有合法 iid
        if isit is not None and (isit & 0xFF) == 1 and PS._is_ptr(isk or 0):
            iid = _i4(rd, isk, 0x18)
            # ★ U5 连带：iid 为 None（读失败）不再等于「不是道具」。
            #   旧写法 `if iid and ...` 把 None 与 0 一起排掉，读失败静默丢槽。
            if iid is None:
                _note_read_fail(isk, 0x18, "itemSkill.itemID 读不到")
            elif 100000000 < iid < 999999999:
                out.append(p)
                continue
        # ② 替身等：skillModel.actionID@0x20 命中 CFG_AID_SLOT
        #    （aid=46 的 sub 不在 ss1..ss10 里，是第 11 个独立槽）
        if PS._is_ptr(sk or 0):
            aid = _i4(rd, sk, 0x20)
            if aid is None:
                _note_read_fail(sk, 0x20, "skillModel.actionID 读不到")
            elif (aid & 0xFFFFFFFF) in PS.CFG_AID_SLOT:
                out.append(p)
    out = sorted(set(out))
    if verbose:
        print("[locate] SpellSlot klass=%#x 实例=%d 道具槽=%d %s  %.0fMB/%.1fs"
              "（坏块 %d）" %
              (klass, len(found), len(out),
               ["%#x" % x for x in out], nread / 1048576.0, time.time() - t0,
               nbad[0]),
              flush=True)
    if nbad[0] and verbose:
        print("[locate] ⚠ locate_extra_slots 有 %d 个块读失败被跳过（首个：%s）"
              % (nbad[0], nbad[1]), flush=True)
    return out


_CACHE_OK = {"key": None, "base": None, "extra": None}


_META = {"pid": None, "lo": None, "hi": None}
# ★ U1：_meta_range 的失败原因节流表。键 (pid, why)，值 = 上次打印时刻。
_META_WARN = {}


def _meta_warn(pid, why, detail):
    """同一 (pid, why) 60s 只打一行 —— 轮询每拍都会调 _meta_range，
    不节流会把日志刷穿；但「元数据段没抓到」这件事必须至少出现一次某处。"""
    now = time.time()
    key = (pid, why)
    if now - _META_WARN.get(key, 0.0) < 60.0:
        return
    _META_WARN[key] = now
    print("[ui] ⚠ _meta_range(pid=%s) 失败：%s —— %s" % (pid, why, detail),
          flush=True)


def _meta_range(rd):
    """当前进程的 il2cpp 类元数据区间。从 self.actor 的 klass 指针反推。

    ★ 2026-11-16：原来四处写死 0x718a00000000..0x718a40000000，
      游戏重启后堆换到 0x764e*，该区间 0 段 → locate 扫 0 段、
      校验恒 false → UC.read() 恒 {}、角色技能全「—」。
      元数据段每次重启都换，只能实测；actor 的 klass 一定落在里面。

    ★ U1（审计 §5 U1 / §8 P0#2）：旧实现用 (0, 0) 这一个返回值同时表达
      四种完全不同的失败 —— no-actor（没定位过 actor）、q64 失败或值太小、
      klass 不落在任何映射段、maps 读不到 —— 而且全程零日志。调用方
      `if not (META_LO and META_HI): return 0` 只能看到「不算」，看不到为什么，
      「元数据段没抓到」和「组件真不合格」永远同形。
      现在返回 (lo, hi, why)：why ∈ {"ok","cache","no-actor","no-maps",
      "klass-out-of-range"}；(0,0) 只在 why != "ok"/"cache" 时出现，
      且每次非 ok 都打印一行（同一 pid 同原因 60s 只打一次，靠 _META_WARN 节流）。
    """
    import addr_live as A
    pid = rd.pid()
    if _META["pid"] == pid and _META["lo"]:
        return _META["lo"], _META["hi"], "cache"
    def _fail(why, detail):
        _meta_warn(pid, why, detail)
        return 0, 0, why
    a = 0
    try:
        st = A._load()
        a = ((st.get("self") or {}).get("actor")) or 0
    except Exception as e:
        return _fail("no-actor", "addr_live.json 读不出来（%s: %s）" %
                     (type(e).__name__, e))
    if not a:
        return _fail("no-actor", "addr_live.json 里没有 self.actor —— 还没定位过角色，"
                                " 这不是「元数据段不存在」")
    try:
        k = A.q64(rd, int(a))
    except Exception as e:
        return _fail("no-actor", "读 actor=%#x 的 klass 抛异常（%s: %s）" %
                     (int(a), type(e).__name__, e))
    if k is None:
        # ★ U1 + A1：q64 返回 None 表示「读不到」（含设备毒值被过滤），
        #   与「读到 0」完全不同；旧代码 `k = 0` 把两种混成一种。
        return _fail("no-actor", "读 actor=%#x 的 klass 返回 None（读失败/毒值/短读）"
                     % int(a))
    if not k or k < 0x1000:
        return _fail("no-actor", "actor=%#x 的 klass=%r 不是合法指针" % (int(a), k))
    try:
        rows = A.maps(pid)
    except Exception as e:
        return _fail("no-maps", "A.maps(%s) 失败（%s: %s）" % (pid, type(e).__name__, e))
    for lo, hi, _perm, _nm in rows:
        if lo <= k < hi:
            _META.update(pid=pid, lo=lo, hi=hi)
            return lo, hi, "ok"
    return _fail("klass-out-of-range",
                 "klass=%#x 不落在任何映射段里（%d 段，进程换过或 klass 读到脏值）"
                 % (k, len(rows)))


def _rw_segs(rd, min_mb=0.0625, max_mb=512.0, tag=""):
    """全部 rw 段（不再用地址区间猜，靠结构校验把关）。

    ★ U2（审计 §8 P0#3）：旧实现返回 [] 时，locate() 的 for 循环零次迭代，
      最后只打一行「[locate] 未找到有效组件」—— 与「真扫了 1000MB 没命中」
      完全同形。这是本项目最容易骗过自己的一种失败：看起来在扫，其实一段
      都没扫。现在 rw 段数为 0 时明确打印「rw 段数为 0」以及三个可能原因，
      并区分是「没有 rw 段」还是「有 rw 段但大小全被过滤掉」。
    返回 (segs, n_rw)：n_rw = 未做大小过滤的 rw 段数，便于调用方区分。
    """
    import addr_live as A
    pid = rd.pid()
    rows = A.maps(pid)          # 失败会 raise（A6），不会再静默返回 []
    out = []
    n_rw = 0
    for lo, hi, perm, nm in rows:
        if not perm.startswith("rw"):
            continue
        n_rw += 1
        mb = (hi - lo) / 1048576.0
        if min_mb <= mb <= max_mb:
            out.append((lo, hi))
    if not out:
        print("[ui] ⚠ %srw 段数为 0（pid=%s，总映射 %d 段，其中 rw %d 段；"
              "筛选 min_mb=%g max_mb=%g）——"
              "  注意这不是「扫完了没命中」，是「一段都没扫」。"
              "  可能：1) 进程刚起/已退出 2) su cat maps 只拿到共享库"
              " 3) 堆段大小落在筛选窗外"
              % (tag, pid, len(rows), n_rw, min_mb, max_mb), flush=True)
    return out, n_rw


_CACHE_MISS = {}


def _cache_miss(why, detail, pid=None):
    """★ U3：缓存未命中/失效的原因（同一 (pid, why) 30s 只打一行）。

    旧实现在 _cached 里 6 个失败分支全是裸 `return None, []`，调用方
    只能看到「没有 base」，看不到是缓存文件没了、pid 变了、pm 不匹配、
    klass 越界还是首槽指针坏了 —— 这些都是不同层面的故障，混成一种
    就必然导致「面板全 —」查不出原因。
    """
    now = time.time()
    key = (pid, why)
    if now - _CACHE_MISS.get(key, 0.0) < 30.0:
        return
    _CACHE_MISS[key] = now
    print("[ui] ⚠ 缓存不可用（%s）：%s" % (why, detail), flush=True)


def _cached(rd, pm):
    """取缓存的 UI 组件 base + 独立槽地址。

    ★ 适配性修复（21:44）：换忍者 / 重开一局**只换 PlayerModel**，
      BattleUISkillComponent 对象是常驻的，游戏自己把 +0x258 指向新 pm。
      实测换忍者后 base+0x258 精确等于新 pm、十槽全有效、klass 正确、
      extra_slots 地址也仍在。旧实现拿缓存文件里的 pm 硬比对，一换忍者
      就返回 None → UC.read() 0 槽 → 面板主技能全显示「—」。

    ★ 性能：结构校验按 (pid,pm) 缓存结果，稳态零 RPC；pm 变化时才做
      一次轻量 Batch 校验（3 个地址 + extra klass），避免逐次 _q8
      造成 68 次串行 RPC / 3 秒每拍。
    """
    key = (rd.pid(), pm)
    ok = _CACHE_OK
    if ok["key"] == key and ok["base"]:
        return ok["base"], list(ok["extra"] or [])
    try:
        # ★ U3：裸 open() 会泄漏 fd（每拍一次，稳态下句柄涨到几千）。
        #   顺便把「文件不存在」与「内容坏了」在日志里分开。
        try:
            with open(CACHE, "r", encoding="utf-8") as _f:
                c = json.load(_f)
        except FileNotFoundError:
            _cache_miss("no-file", "缓存文件 %s 不存在（还没 locate 过？）" % CACHE)
            return None, []
        except Exception as e:
            _cache_miss("bad-json", "%s 解析失败（%s: %s）" %
                        (CACHE, type(e).__name__, e))
            return None, []
        if c.get("pid") != rd.pid():
            _cache_miss("pid-changed",
                        "缓存 pid=%r ≠ 当前 %r（进程重启过，需要重定位）"
                        % (c.get("pid"), rd.pid()))
            return None, []
        try:
            base = int(c["base"], 16)
        except Exception as e:
            _cache_miss("bad-base", "缓存 base=%r 不是十六进制串（%s: %s）"
                        % (c.get("base"), type(e).__name__, e))
            return None, []
        meta_lo, meta_hi, _mwhy = _meta_range(rd)
        # ★ U3（审计 §5 U3 / P1#21）：旧实现 meta_lo==meta_hi==0 时
        #   `meta_lo <= x < meta_hi` 恒 False ⇒ 缓存永久失效，而失效理由
        #   （元数据段没抓到）从不出现。现在元数据段拿不到就直接说明
        #   「缓存校验无法进行」，不再假装是「缓存里的 klass 不对」。
        if not (meta_lo and meta_hi):
            _meta_warn(rd.pid(), _mwhy,
                       "没有元数据区间，缓存里的 klass 无法校验 → 本次不用缓存")
            return None, []
        # 轻量校验：pm@0x258 + 组件 klass + 首槽指针，一次 Batch
        b = PS.Batch(rd)
        b.i64(base + 0x258)
        b.i64(base + 0x00)
        b.i64(base + 0x38)
        if not b.flush():
            _cache_miss("read-fail",
                        "批量读 base=%#x 的 3 个字段失败（读不到，不是「不匹配」）"
                        % base, rd.pid())
            return None, []
        if b.get_ptr(base + 0x258) != pm:
            _cache_miss("pm-mismatch",
                        "base=%#x 的 +0x258 指向 %r，期望 pm=%#x"
                        % (base, b.get_ptr(base + 0x258), pm), rd.pid())
            return None, []
        if not (meta_lo <= (b.get_i64(base) or 0) < meta_hi):
            _cache_miss("klass-out",
                        "base=%#x 的 klass=%r 不在 [%#x, %#x)"
                        % (base, b.get_i64(base), meta_lo, meta_hi), rd.pid())
            return None, []
        if not PS._is_ptr(b.get_ptr(base + 0x38) or 0):
            _cache_miss("bad-slot0",
                        "base=%#x 的 +0x38 首槽指针无效（%r）"
                        % (base, b.get_ptr(base + 0x38)), rd.pid())
            return None, []
        # extra_slots：批量读 obj+0 与 +0x18，过滤失效项
        xs = [int(x, 16) for x in (c.get("extra_slots") or [])]
        be = PS.Batch(rd)
        for p in xs:
            be.i64(p + 0x00)
            be.i64(p + 0x18)
        # ★ U3：旧代码 be.flush() 不看返回值 —— flush 失败时 vals 全 None，
        #   `(be.get_i64(p) or 0)` 得 0 ⇒ meta_lo <= 0 恒 False ⇒ extra 恒空，
        #   于是「额外槽读失败」永远表现为「没有额外槽」。必须显式判。
        if xs and not be.flush():
            print("[ui] ⚠ 缓存里的 %d 个 extra_slots 批量读失败 → 本次按 0 个额外槽"
                  "返回（这是「读不到」，不是「没有额外槽」）；base 仍可用"
                  % len(xs), flush=True)
            extra = []
        elif xs:
            extra = [p for p in xs
                     if meta_lo <= (be.get_i64(p) or 0) < meta_hi
                     and PS._is_ptr(be.get_ptr(p + 0x18) or 0)]
            if len(extra) != len(xs):
                print("[ui] ⚠ 缓存里 %d 个 extra_slots 有 %d 个已失效（klass 越界或"
                      " +0x18 指针坏）→ 本次只用剩下的 %d 个"
                      % (len(xs), len(xs) - len(extra), len(extra)), flush=True)
        else:
            extra = []
        ok.update(key=key, base=base, extra=extra)
        return base, extra
    except Exception as e:
        # ★ U3：旧代码这里裸 `except Exception: return None, []`，
        #   任何 UnboundLocalError/AttributeError/IOError 都会被读成「缓存没有」。
        _cache_miss("exception", "%s: %s" % (type(e).__name__, e), rd.pid())
        return None, []


def _f32_from_i32(v):
    if v is None:
        return None
    return round(struct.unpack("<f", struct.pack("<I", v & 0xFFFFFFFF))[0], 4)


def _str_prepare(B, p):
    if PS._is_ptr(p or 0):
        B.i32(p + 0x10)
        for k in range(20):
            B.i32(p + 0x14 + 4 * k)


def _str_get(B, p):
    if not PS._is_ptr(p or 0):
        return None
    ln = B.get_i32(p + 0x10)
    if ln is None or not (0 < ln <= 40):
        return None
    buf = bytearray()
    for k in range((ln + 1) // 2):
        v = B.get_i32(p + 0x14 + 4 * k)
        if v is None:
            return None
        buf += struct.pack("<I", v & 0xFFFFFFFF)
    try:
        return buf[:ln * 2].decode("utf-16-le", "replace")
    except Exception:
        return None


_RT_CD = {"key": None, "map": {}}
# ★ CD 链路失败原因节流表：(why) -> 上次打印时刻
_RTCD_WARN = {}


def _rtcd_warn(why, detail):
    """同一原因 30s 只打一行。CD 链路每拍都会跑，不节流会刷穿日志；
    但「运行时 CD 读不到」必须至少出现一次，否则面板上的 CD 永远看起来是对的。"""
    now = time.time()
    if now - _RTCD_WARN.get(why, 0.0) < 30.0:
        return
    _RTCD_WARN[why] = now
    print("[ui] ⚠ CD 链路（%s）：%s" % (why, detail), flush=True)


def _modify_cd(rd, S):
    """SkillModel.m_modifyCdTime@0x198 —— 运行时**当前生效** CD 总帧。

    ★ 22:27 老板：主动替身忍者的替身主动 CD 不一定是 15s，
      写死 _skillInfos[0].cd(450 帧) 会错。m_modifyCdTime 是运行时修正槽：
        KHTssSdtIntSlot+0x10 → inner(TssSdtIntSlot)
        inner+0x10 → Int32[] arr / inner+0x18 → xor_key
        cd = arr[0] ^ key
      实机 90425_p 解出 45116 ^ 45566 = 450（默认 15s）；
      主动替身忍者会解出 600 / 750 等，自动适配，无需猜值。
    """
    out = {}
    try:
        b1 = PS.Batch(rd)                       # L1 skillModel+0x198 → slot
        for e in S:
            if PS._is_ptr(e["sk"] or 0):
                b1.i64(e["sk"] + 0x198)
        if not b1.flush():
            _rtcd_warn("modify-l1", "L1 读 SkillModel+0x198 失败 → 没有运行时修正 CD")
            return out
        sl = [(e, b1.get_ptr(e["sk"] + 0x198)) for e in S
              if PS._is_ptr(e["sk"] or 0)]
        sl = [(e, p) for e, p in sl if PS._is_ptr(p or 0)]
        b2 = PS.Batch(rd)                       # L2 slot+0x10 → inner
        for e, p in sl:
            b2.i64(p + 0x10)
        if not b2.flush():
            _rtcd_warn("modify-l2", "L2 读 slot+0x10 失败 → 没有运行时修正 CD")
            return out
        inn = [(e, b2.get_ptr(p + 0x10)) for e, p in sl]
        inn = [(e, p) for e, p in inn if PS._is_ptr(p or 0)]
        b3 = PS.Batch(rd)                       # L3 arr / xor_key
        for e, p in inn:
            b3.i64(p + 0x10)
            b3.i32(p + 0x18)
        if not b3.flush():
            _rtcd_warn("modify-l3", "L3 读 arr/xor_key 失败 → 没有运行时修正 CD")
            return out
        b4 = PS.Batch(rd)                       # L4 arr[0]
        for e, p in inn:
            a = b3.get_ptr(p + 0x10)
            if PS._is_ptr(a or 0):
                b4.i32(a + 0x20)
        if not b4.flush():
            _rtcd_warn("modify-l4", "L4 读 arr[0] 失败 → 没有运行时修正 CD")
            return out
        for e, p in inn:
            a = b3.get_ptr(p + 0x10)
            key = b3.get_i32(p + 0x18)
            if not PS._is_ptr(a or 0) or key is None:
                continue
            v = b4.get_i32(a + 0x20)
            if v is None:
                continue
            cd = (v ^ key) & 0xFFFFFFFF
            if 0 < cd <= 30000:
                out[e["ss"]] = int(cd)
    except Exception as e:
        # ★ 审计 §5 U3/U4 同类：旧代码 `except Exception: pass` —— m_modifyCdTime
        #   链路任何一步炸掉（批次超预算 ReadBudgetExceeded / 设备断连 / 结构变了）
        #   都表现为「没有运行时修正 CD」，于是 _runtime_cd 静默退回 group 路径，
        #   而 group 路径给出的可能正是被修正前的旧值。必须出声。
        _rtcd_warn("modify-cd", "%s: %s → 本拍没有运行时修正 CD（退回 group 路径）"
                   % (type(e).__name__, e))
    return out


def _runtime_cd(rd, S):
    """运行时权威 CD 总帧 —— 全忍者通用，不依赖磁盘配置表。

    链路：SpellSlot+0x20 skillModel → SkillModel+0xd0 group(SkillGroup)
          → group+0x50 _skillInfos(List) → _items[0] → SkillInfo+0x34 cd(明文)
    实机：90248_p（切换形态忍者，磁盘表无此 resID）
          aid=37→300、aid=38→360；与 _tssCd_times 解码
          45266^45566=300 / 45206^45566=360 完全一致。
    按 (pid, skillModel 指针集合) 缓存，稳态零成本，换忍者自动重读。
    """
    key = (rd.pid(), tuple(sorted((e["ss"], e["sk"] or 0) for e in S)))
    if _RT_CD["key"] == key:
        return _RT_CD["map"]
    # ★ 22:27：优先运行时修正 CD（主动替身 / 技能等级 / 形态变化会改这个值）
    out = _modify_cd(rd, S)
    if out:
        _RT_CD.update(key=key, map=out)
        return out
    try:
        b1 = PS.Batch(rd)                       # L1 skillModel+0xd0 → group
        for e in S:
            if PS._is_ptr(e["sk"] or 0):
                b1.i64(e["sk"] + 0xd0)
        if not b1.flush():
            _rtcd_warn("group-l1", "L1 读 SkillModel+0xd0 失败 → 拿不到权威 CD")
            return out
        g = [(e, b1.get_ptr(e["sk"] + 0xd0)) for e in S
             if PS._is_ptr(e["sk"] or 0)]
        g = [(e, p) for e, p in g if PS._is_ptr(p or 0)]
        b2 = PS.Batch(rd)                       # L2 group+0x50 → List
        for e, p in g:
            b2.i64(p + 0x50)
        if not b2.flush():
            _rtcd_warn("group-l2", "L2 读 group+0x50 失败 → 拿不到权威 CD")
            return out
        li = [(e, b2.get_ptr(p + 0x50)) for e, p in g]
        li = [(e, p) for e, p in li if PS._is_ptr(p or 0)]
        b3 = PS.Batch(rd)                       # L3 List+0x10 → array
        for e, p in li:
            b3.i64(p + 0x10)
        if not b3.flush():
            _rtcd_warn("group-l3", "L3 读 List+0x10 失败 → 拿不到权威 CD")
            return out
        ar = [(e, b3.get_ptr(p + 0x10)) for e, p in li]
        ar = [(e, p) for e, p in ar if PS._is_ptr(p or 0)]
        b4 = PS.Batch(rd)                       # L4 array+0x20 → SkillInfo[0]
        for e, p in ar:
            b4.i64(p + 0x20)
        if not b4.flush():
            _rtcd_warn("group-l4", "L4 读 array+0x20 失败 → 拿不到权威 CD")
            return out
        si = [(e, b4.get_ptr(p + 0x20)) for e, p in ar]
        si = [(e, p) for e, p in si if PS._is_ptr(p or 0)]
        b5 = PS.Batch(rd)                       # L5 SkillInfo+0x34 → cd frames
        for e, p in si:
            b5.i32(p + 0x34)
        if not b5.flush():
            _rtcd_warn("group-l5", "L5 读 SkillInfo+0x34 失败 → 拿不到权威 CD")
            return out
        for e, p in si:
            cd = b5.get_i32(p + 0x34)
            if cd and 0 < cd <= 30000:
                out[e["ss"]] = int(cd)
    except Exception as e:
        _rtcd_warn("group-cd", "%s: %s → 本拍拿不到权威 CD 总帧，槽里 cd_total_frames"
                   " 会是 None（不是 0）" % (type(e).__name__, e))
    if not out:
        # ★ 旧代码无条件 `_RT_CD.update(key=key, map=out)`：一次瞬时失败（设备抖动/
        #   批次超预算/结构没就绪）就把 (pid, 槽位集合) → 空 map 永久钉死，之后每拍
        #   都命中缓存直接返回 {}，CD 总帧在整局里再不恢复。空结果不进缓存。
        _rtcd_warn("empty", "本拍 CD 总帧为空 → 不写入缓存（下一次会重试）")
        return out
    _RT_CD.update(key=key, map=out)
    return out


_READ_MISS = {}


def _read_miss(why, detail, pid=None):
    """★ U4（审计 §8 P0#4）：read() 的空返回必须能出声。

    轮询线程调用的是 read(..., allow_locate=False)，旧实现在这条路径上
    `return {}` 零日志 —— 面板全「—」时没人知道是没定位、没缓存、还是
    读失败。同一 (pid, why) 30s 只打一行，不刷屏。
    """
    now = time.time()
    key = (pid, why)
    if now - _READ_MISS.get(key, 0.0) < 30.0:
        return
    _READ_MISS[key] = now
    print("[ui] ⚠ read() 返回空（%s）：%s" % (why, detail), flush=True)


def read(rd, st, allow_locate=False, locate_sec=25.0, locate_max_mb=600.0):
    """{cd_slot: {...}} —— 全 Batch 批量读，稳态 ~70ms/拍。

    每槽输出 usable / is_cd_slot / enable_touch / icon_gray / escape /
    charge_curr/max / label / fill / pips / item_iid 等游戏本体真值。

    ★ U4：所有 `return {}` 分支都会通过 _read_miss 打印一次原因（30s/原因）。
      返回类型不变（仍是 dict），调用方零改动。
    """
    pm = _pm(rd, st)
    if not PS._is_ptr(pm or 0):
        _read_miss("no-pm",
                   "st 里没有可用的 PlayerModel（self.actor+%#x 读不到/为 0）"
                   % PS.ACTOR_MODEL, rd.pid())
        return {}
    base, extra = _cached(rd, pm)
    if base is None:
        if not allow_locate:
            _read_miss("no-cache",
                       "缓存里没有可用的 base（pm=%#x）；allow_locate=False →"
                       " 本拍不扫描，只等允许扫描的那一拍" % pm, rd.pid())
            return {}
        base = locate(rd, st, sec=locate_sec, max_mb=locate_max_mb,
                      verbose=False)
        _, extra = _cached(rd, pm)
    if not base:
        _read_miss("locate-none",
                   "locate 跑完仍然没有 base（扫描未命中/被 rw 段数为 0 挡住）",
                   rd.pid())
        return {}
    amap = {}
    try:
        amap = PS.aid_slot_map(rd, st) or {}
    except Exception as e:
        _read_miss("aid-map",
                   "aid_slot_map 抛异常（%s: %s）→ 本拍只能用写死的 CFG_AID_SLOT，"
                   " 换忍者/换形态时归槽可能错" % (type(e).__name__, e), rd.pid())
    if not amap:
        _read_miss("aid-map-fallback",
                   "aid_slot_map 返回空 → 本拍用写死的 CFG_AID_SLOT 归槽"
                   "（这是降级，不是「游戏里就是这套映射」）", rd.pid())
        amap = PS.CFG_AID_SLOT

    # ── L1：主 10 槽 + 缓存里的独立道具槽 ──────────────────────────
    b1 = PS.Batch(rd)
    b1.i64(base + 0x258)
    for i in range(10):
        b1.i64(base + 0x38 + 8 * i)
    if not b1.flush():
        _read_miss("l1-flush",
                   "L1 批量读失败（base=%#x 的 pm + 10 个槽指针）—— 是「读不到」，"
                   "不是「组件不匹配」" % base, rd.pid())
        return {}
    if b1.get_ptr(base + 0x258) != pm:
        _read_miss("l1-pm-changed",
                   "base=%#x 的 +0x258 已指向别的 pm（期望 %#x，实际 %r）→"
                   " 换忍者/换局，下一拍重定位"
                   % (base, pm, b1.get_ptr(base + 0x258)), rd.pid())
        return {}
    slots = [(i + 1, b1.get_ptr(base + 0x38 + 8 * i)) for i in range(10)]
    slots = [(i, s) for i, s in slots if PS._is_ptr(s)]
    for j, x in enumerate(extra):
        slots.append((100 + j, x))

    # ── L2：SpellSlot 全部字段 ─────────────────────────────────────
    b2 = PS.Batch(rd)
    for i, s in slots:
        b2.i64(s + 0x18)      # cooldownHandle
        b2.i64(s + 0x20)      # skillModel
        b2.i64(s + 0x28)      # itemSkill
        b2.i32(s + 0x30)      # _enableTouch
        b2.i32(s + 0x31)      # isItemSkill
        b2.i32(s + 0x44)      # ★ isCD
        b2.i32(s + 0x48)      # isCDTimeEscape (float 位模式)
    if not b2.flush():
        _read_miss("l2-flush",
                   "L2 批量读 %d 个槽的字段失败 → 本拍 0 槽（读不到，不是没有技能）"
                   % len(slots), rd.pid())
        return {}
    S = []
    for i, s in slots:
        ch = b2.get_ptr(s + 0x18)
        if not PS._is_ptr(ch or 0):
            continue
        S.append(dict(ss=i, s=s, ch=ch,
                      sk=b2.get_ptr(s + 0x20),
                      isk=b2.get_ptr(s + 0x28),
                      enable=b2.get_i32(s + 0x30),
                      is_item=b2.get_i32(s + 0x31),
                      is_cd_slot=b2.get_i32(s + 0x44),
                      escape_raw=b2.get_i32(s + 0x48)))

    # ── L3：SpellCooldown / SkillModel / ItemSkill ─────────────────
    b3 = PS.Batch(rd)
    for e in S:
        ch, sk, isk = e["ch"], e["sk"], e["isk"]
        for o in (0x18, 0x28, 0x30, 0x38, 0x40, 0x100, 0x108):
            b3.i64(ch + o)
        b3.i32(ch + 0x60)
        if PS._is_ptr(sk or 0):
            b3.i32(sk + 0x20)          # actionID
        if PS._is_ptr(isk or 0):
            b3.i32(isk + 0x18)         # iid
            b3.i32(isk + 0x1c)         # cdTimes
            b3.i32(isk + 0x24)         # lastFrameIndex
            b3.i64(isk + 0x30)         # SkillGroup
    if not b3.flush():
        _read_miss("l3-flush",
                   "L3 批量读 %d 个槽的 SpellCooldown 字段失败 → 本拍 0 槽"
                   % len(S), rd.pid())
        return {}

    # ── L4：UISprite / UILabel / 数组 / EP / SkillGroup.aid ─────────
    b4 = PS.Batch(rd)
    for e in S:
        ch = e["ch"]
        e["icon"] = b3.get_ptr(ch + 0x18)
        e["spr"] = b3.get_ptr(ch + 0x28)
        e["lab"] = b3.get_ptr(ch + 0x30)
        e["pts"] = b3.get_ptr(ch + 0x38)
        e["gpts"] = b3.get_ptr(ch + 0x40)
        e["eps"] = [b3.get_ptr(ch + 0x100), b3.get_ptr(ch + 0x108)]
        e["init"] = b3.get_i32(ch + 0x60)
        # ★ U6（审计 §8 P1#22）：旧写法 `get_i32(...) if _is_ptr else None`
        #   用同一个 None 同时表示「skillModel 指针无效」和「读失败」，
        #   下游 `if e["aid"] else None` 只能看到「没有 aid」，无法区分。
        #   现在拆成 aid（值或 None）+ aid_why（none-ptr / read-fail / ok）。
        if PS._is_ptr(e["sk"] or 0):
            _aid = b3.get_i32(e["sk"] + 0x20)
            e["aid"] = _aid
            if _aid is None:
                e["aid_why"] = "read-fail"
                _note_read_fail(e["sk"], 0x20, "SkillModel.actionID 读不到")
            else:
                e["aid"] &= 0xFFFFFFFF
                e["aid_why"] = "ok"
        else:
            e["aid"] = None
            e["aid_why"] = "none-ptr"
        e["iid"] = b3.get_i32(e["isk"] + 0x18) if PS._is_ptr(e["isk"] or 0) else None
        e["cd_frames"] = b3.get_i32(e["isk"] + 0x1c) if PS._is_ptr(e["isk"] or 0) else None
        e["last_frame"] = b3.get_i32(e["isk"] + 0x24) if PS._is_ptr(e["isk"] or 0) else None
        e["grp"] = b3.get_ptr(e["isk"] + 0x30) if PS._is_ptr(e["isk"] or 0) else None
        for spr in (e["icon"], e["spr"]):
            if PS._is_ptr(spr or 0):
                b4.i32(spr + SPR_GRAY)
                b4.i32(spr + SPR_FILL)
        if PS._is_ptr(e["lab"] or 0):
            b4.i64(e["lab"] + LAB_TEXT)
            b4.i64(e["lab"] + LAB_PROC)
        for arr in (e["pts"], e["gpts"]):
            if PS._is_ptr(arr or 0):
                b4.i32(arr + 0x18)
        for ep in e["eps"]:
            if PS._is_ptr(ep or 0):
                b4.i32(ep + 0x40)
                b4.i32(ep + 0x44)
                b4.i32(ep + 0x48)
        if PS._is_ptr(e["grp"] or 0):
            b4.i32(e["grp"] + 0x30)   # SkillGroup.actionID → 道具归槽
    if not b4.flush():
        # ★ U4 连带：L4 读的是图标灰显/填充/标签/充能点这些**显示字段**。
        #   读失败时 b4 里全是 None，旧代码会让它们静默变成「没图标/没充能」，
        #   现在明确说明「本拍显示字段缺失」，但槽本身仍然返回（cd 真值来自 L3）。
        print("[ui] ⚠ L4 批量读 %d 个槽的显示字段失败 → 本拍 gray/fill/label/pips"
              "/charge 全为 None（是「读不到」，不是「没有充能机制」）" % len(S),
              flush=True)

    # ── L5：String 内容 ────────────────────────────────────────────
    b5 = PS.Batch(rd)
    for e in S:
        if PS._is_ptr(e["lab"] or 0):
            e["p_text"] = b4.get_ptr(e["lab"] + LAB_TEXT)
            e["p_proc"] = b4.get_ptr(e["lab"] + LAB_PROC)
            _str_prepare(b5, e["p_text"])
            _str_prepare(b5, e["p_proc"])
        else:
            e["p_text"] = e["p_proc"] = None
    if not b5.flush():
        print("[ui] ⚠ L5 批量读 %d 个槽的 Label 字符串失败 → 本拍 label/label_num"
              " 全为 None（读不到文本，不是「没有文字」）" % len(S), flush=True)

    rt_cd = _runtime_cd(rd, S)      # ★ 运行时 SkillGroup 权威 CD 总帧
    out = {}
    for e in S:
        def gray(spr):
            v = b4.get_i32(spr + SPR_GRAY) if PS._is_ptr(spr or 0) else None
            return (v & 0xFF) if v is not None else None

        def fill(spr):
            v = b4.get_i32(spr + SPR_FILL) if PS._is_ptr(spr or 0) else None
            return _f32_from_i32(v)

        pips = b4.get_i32(e["pts"] + 0x18) if PS._is_ptr(e["pts"] or 0) else None
        gpip = b4.get_i32(e["gpts"] + 0x18) if PS._is_ptr(e["gpts"] or 0) else None
        cmax = ccurr = cshow = None
        for ep in e["eps"]:
            if not PS._is_ptr(ep or 0):
                continue
            mx = b4.get_i32(ep + 0x40)
            if mx is not None and 0 <= mx <= 20:
                cmax, ccurr = mx, b4.get_i32(ep + 0x44)
                sv = b4.get_i32(ep + 0x48)
                cshow = (sv & 0xFF) if sv is not None else None
                break
        g_aid = b4.get_i32(e["grp"] + 0x30) if PS._is_ptr(e["grp"] or 0) else None
        if g_aid is not None:
            g_aid &= 0xFFFFFFFF
        slot = amap.get(e["aid"]) if e["aid"] else None
        # ★ 22:12：道具槽（isItemSkill=1）以 iid 前缀为准。
        #   SkillGroup.actionID 40/41 会把通灵/密卷对调（老板实测），
        #   920xxx→summon / 93xxxx→scroll 才是游戏装备真值。
        _isit = (e["is_item"] & 0xFF) if e["is_item"] is not None else 0
        if _isit == 1 and e["iid"] and 100000000 < e["iid"] < 999999999:
            _islot = PS.item_iid_slot(e["iid"])
            if _islot in ("summon", "scroll"):
                slot = _islot
        if not slot and g_aid:
            slot = PS.CFG_AID_SLOT.get(g_aid)      # 最后兜底

        # ★ 老板 21:20：SkillEpComponent 是**常驻对象**，换忍者后残留
        #   max=2 curr=0（当前忍者无充能点却显示 0/2）。
        #   只有 spellPointsSprite[] / spellPointsGraySprite[] 真有元素
        #   （pips>0）才说明该槽当前启用了充能点机制，否则整组充能字段作废。
        has_charge_ui = bool(
            (pips and 0 < pips <= 32) or (gpip and 0 < gpip <= 32))
        if not has_charge_ui:
            cmax = ccurr = cshow = None

        icd = (e["is_cd_slot"] & 0xFF) if e["is_cd_slot"] is not None else None
        en = (e["enable"] & 0xFF) if e["enable"] is not None else None
        isit = (e["is_item"] & 0xFF) if e["is_item"] is not None else None
        igray = gray(e["icon"])
        esc = _f32_from_i32(e["escape_raw"])
        cdfill = fill(e["spr"])
        # ★ 老板 21:04 + 21:10 定稿：
        #   · isCD@0x44 是**粘滞标志**（曾进过 CD，escape 354s 仍为 1）→ 不用
        #   · cooldownSprite.mFillAmount 实测**恒定不变**（0.0017~1.0）→ 不用
        #   · isCDTimeEscape@0x48 才是游戏本体 CD 计数，且**递增**（已过秒数，
        #     +1.055s/拍，使用/形态切换时归零）—— 老板：「cd 会变为增长，而不是降低」
        #   → 可用性只看这三项游戏本体状态：
        #     iconSprite.mIsGray（灰置/封印）+ _enableTouch + SkillEp.curr（充能耗尽）
        reasons = []
        if igray:
            reasons.append("gray")
        if en == 0:
            reasons.append("disabled")
        if cmax and cmax > 0 and ccurr == 0:
            reasons.append("charge0")
        # ★ 22:43 决定性修正：cooldownLabel.mText 就是游戏**显示给玩家的
        #   实时剩余 CD 秒数**（实机 14→10→6→2→'1'），CD 结束变回按键编号。
        #   cooldownSprite.mFillAmount 是连续进度（1.0→0.003），作「CD 中」
        #   判据。此前只在就绪稳态观测，误判为「按键编号 / 静态残留」，
        #   改用 esc 推算 → 各种操作加 CD 时全部对不上。
        lab_txt = _str_get(b5, e["p_text"])
        lab_num = None
        try:
            if lab_txt and lab_txt.strip().isdigit():
                v = int(lab_txt.strip())
                if 0 <= v <= 999:
                    lab_num = float(v)
        except Exception as e:
            # 这里 pass 是有意的降级：lab_num 的「没有数字标签」本来就是 None，
            # 解析失败与「不是数字标签」在语义上确实是同一个结果（不像读失败那样
            # 需要对上层报警）。留注释说明这是判断过的，不是遗漏。
            _ = e
        # ★ 22:59 修「三个恒有 CD」(三技能 23s / 奥义 1s / 子技能2 23s)：
        #   这些槽稳态 cooldownSprite.fill **恰好 =1.0**（遮罩残留），
        #   label 是按键编号 '23'/'1'，用 fill>0.02 会误判成恒 CD。
        #   真实 CD 中 fill 是**递减中间值** (1.0→0.794→0.461→0.125→0.003)
        #   且 icon_gray=1 / enableTouch=0 / isCD=1；稳态三槽 gray=0、
        #   usable=True、isCD=0 → 全部排除。
        #   （CD 第一拍 fill=1.0 会漏一拍，可接受，不再产生假 CD。）
        in_cd = (cdfill is not None and 0.02 < cdfill < 0.99
                 and lab_num is not None and lab_num >= 1
                 and (igray == 1 or en == 0 or icd == 1))
        rec = {
            "ss": e["ss"], "actionID": e["aid"], "slot": slot,
            "addr": "%#x" % e["ch"],
            "usable": not reasons, "unusable_reason": reasons,
            "is_cd_slot": icd, "enable_touch": en, "is_item_skill": isit,
            "isCDTimeEscape": esc,
            "elapsed": esc,                 # 游戏本体递增 CD 计数（秒）
            "cd_total_frames": rt_cd.get(e["ss"]) or e["cd_frames"],
            "icon_gray": igray, "icon_fill": fill(e["icon"]),
            "is_cd": bool(reasons), "fill": cdfill,
            "gray": gray(e["spr"]),
            "label": lab_txt,
            "label_num": lab_num,
            "in_cd": bool(in_cd),
            "cd_remain": lab_num if in_cd else None,   # ★ 游戏本体实时剩余秒数
            "label_proc": _str_get(b5, e["p_proc"]),
            "initUseTimes": e["init"],
            "pips": pips if (pips and 0 < pips <= 32) else None,
            "pips_gray": gpip if (gpip and 0 < gpip <= 32) else None,
            "charge_max": cmax, "charge_curr": ccurr,
            "charge_show_cd": cshow,
            "item_iid": e["iid"], "cd_frames": e["cd_frames"],
            "last_frame": e["last_frame"],
        }
        out[slot or ("ss%d" % e["ss"])] = rec
    return out
