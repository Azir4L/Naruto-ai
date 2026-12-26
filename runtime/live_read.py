# -*- coding: utf-8 -*-
"""live_read.py —— 一帧读齐双方全部可读状态（单次批读，目标 <2 ms）

为什么需要它：nrt_env.observe() 原来走 nrt_state.read()，实测 **766 ms**（它会
触发「两侧血量相同就重置」的定位分支）。而 panel_stats.read_hp_orbs 5.3 ms、
cd_live.read 1.7 ms —— 本模块把它们合成 **一把批读**，供 nrt_env / opp_trace /
autoplay 共用。

★ 关键纪律：nrtread 只有 read_i32（32 位有符号），**64 位指针必须读 lo/hi 两个
  槽再拼**；直接 read_i32 一个 8 字节指针只会拿到低半截，表现为全 0 或毒值
  0x7BADBAD(=129686445)。

数据来源（全部走指针链，不扫描）：
  actor  = cd_live 的 actors（scene→pmgr→playerList 自证）
  pm     = actor + 0x390
  hp/mp  = pm + 0x38 → AttributeInfo + 0x1c0(tssHP 槽)/0x1c8(maxhp)/0x1d0(mp)/0x1d4(maxmp)
  aid    = pm + 0x5c0 actionID / +0x5c4 prevActionID / +0x5b8 isAttacking
  frame  = actor + 0x240 → Clock + 0x44（30 fps）
  pos    = actor + 0x50 → Transform + 0x20 起 9 槽 Q32.32，slot0=x slot1=y slot2=z
  cd     = cd_live 的 chains（SkillModel 的 tss 槽，已带 xor key）

用法：
    import live_read
    s = live_read.read()
    s["self"]["hp_max"], s["self"]["cd"]["skill1"]["left"], s["self"]["pos"]
"""
import os
import sys
import struct
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

A_MODEL = 0x390
A_CLOCK = 0x240
A_TF = 0x50
ATTR_INFO = 0x38
A_TSS_HP = 0x1c0
A_MAXHP = 0x1c8
A_MP = 0x1d0
A_MAXMP = 0x1d4
P_AID = 0x5c0
P_PREV = 0x5c4
P_ATK = 0x5b8
P_CANMOVE = 0x410
P_DEAD = 0x379
P_RESTYPE = 0x990
CLK_FRAME = 0x44
FPS = 30.0
TF_SLOTS = 0x20
SLOTS = ('attack', 'skill1', 'skill2', 'skill3', 'ult',
         'scroll', 'summon', 'sub', 'sub2')
TOXIC = 0x7BADBAD

_LR = {}


def _ok(a):
    return 0x1000 < a < 0x7FFFFFFFF000


# ★ 实战（PVP）全局 pm：set_pms() 种进来后，所有 reader() 无参调用都走零扫描建链。
_PMS = None
_PMS_SCENE = 0


def pid(fresh=False, ttl=2.0):
    """当前游戏 pid。★ 必须缓存：`mem_dd.sh_text_su` 每次都是一条 adb 子进程
    （实测 ~40 ms），放进 30 Hz 循环会吃掉整帧预算。"""
    now = time.time()
    v = _LR.get('pid')
    if not fresh and v and (now - _LR.get('pid_ts', 0.0)) < ttl:
        return v
    import mem_dd as MD
    try:
        v = int(MD.sh_text_su('pidof com.tencent.KiHan').strip().split()[0])
    except Exception:
        v = None
    _LR['pid'] = v
    _LR['pid_ts'] = now
    return v


def set_pms(pms, scene=0):
    """★ 2026-12-13 13:4x：把实战（PVP）two-side pm 种进模块。

    PVP 里 resolve 必 scan-miss，而进程里到处都在调 reader()（obs_scroll /
    obs_ninja / live_read.read / hp_sanity / pos_live ...）。逐个改签名既不
    现实也容易漏，所以在**建链成功那一刻**把 pm 种进来，之后所有 reader()
    无参调用自动走 from_pms 零扫描路径。清空传 None。
    """
    global _PMS, _PMS_SCENE
    _PMS = dict(pms) if pms else None
    _PMS_SCENE = int(scene or 0)
    try:
        _LR.pop('c', None)
        _LR.pop('pms', None)
    except Exception:
        pass


def get_pms():
    return dict(_PMS) if _PMS else None


def reader(pms=None, scene=0):
    """共享 cd_live 的 CD 实例（内含 nrtread 连接 + 已解析的链）。

    ★ 2026-12-13 13:2x：新增 pms/scene 入参。给了 pms（{'self':pm,'opp':pm}）就
      走 cd_live.from_pms —— **完全不扫内存**，直接从 PlayerModel 指针建 CD 链。
      这是实战（PVP）唯一走得通的入口：PVP 里 resolve 的 scene 快链与 locate 扫描
      都会 scan-miss，而 fp1 扫出的 fighter table 自带 pm。
    """
    import cd_live as C
    p = pid()
    if not pms and _PMS:
        pms = _PMS
        scene = scene or _PMS_SCENE
    if pms:
        # 复用：同一 pid + 同一对 pm + 链还在，就直接返回（省掉重复建连与读链）
        _k = (int(pms.get('self') or 0), int(pms.get('opp') or 0))
        c = _LR.get('c')
        if (c is not None and p and c.pid == p and c.chains
                and _LR.get('pms') == _k):
            return c
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        c = C.CD(pid=p)
        if not c.from_pms(pms, scene=scene):
            raise RuntimeError('cd_live.from_pms 失败: %s' % (c.stat.get('why'),))
        _LR['c'] = c
        _LR['pms'] = _k
        return c
    c = _LR.get('c')
    if c is not None and p and c.pid == p and c.chains:
        return c
    if c is not None:
        try:
            c.close()
        except Exception:
            pass
    c = C.CD(pid=p)
    if not c.resolve():
        raise RuntimeError('cd_live.resolve 失败: %s' % (c.stat.get('why'),))
    _LR['c'] = c
    return c


def _q(lo, hi):
    """两个 int32 → 无符号 64 位；非法/毒值返回 0。"""
    if lo is None or hi is None:
        return 0
    if lo == TOXIC or hi == TOXIC or lo == -TOXIC or hi == -TOXIC:
        return 0
    v = ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)
    return v


def _s64(lo, hi):
    v = _q(lo, hi)
    if v >= 0x8000000000000000:
        v -= 1 << 64
    return v


def _f32(v):
    try:
        return struct.unpack('<f', struct.pack('<i', int(v)))[0]
    except Exception:
        return float('nan')


class _Ctx(object):
    """一次 read() 的地址登记器。"""

    def __init__(self, rd):
        self.rd = rd
        self.a = []
        self.k = {}
        self.v = None

    def i32(self, name, addr):
        if not _ok(addr or 0):
            self.k[name] = None
            return
        self.k[name] = (len(self.a), 4)
        self.a.append(addr)

    def q64(self, name, addr):
        if not _ok(addr or 0):
            self.k[name] = None
            return
        self.k[name] = (len(self.a), 8)
        self.a.append(addr)
        self.a.append(addr + 4)

    def s64(self, name, addr):
        self.q64(name, addr)

    def flush(self):
        self.v = self.rd.read_i32(self.a) if self.a else []
        self.a = []
        return self

    def i(self, name):
        e = self.k.get(name)
        if not e:
            return None
        return self.v[e[0]]

    def q(self, name):
        e = self.k.get(name)
        if not e:
            return 0
        return _q(self.v[e[0]], self.v[e[0] + 1])

    def s(self, name):
        e = self.k.get(name)
        if not e:
            return None
        return _s64(self.v[e[0]], self.v[e[0] + 1])


def _tss_many(rd, slots, is_long=True):
    """多个 TSS 槽一起解，3 轮批读搞定（每侧单独解要 3 轮，双方 6 轮）。

    slots: {name: slot_addr}  返回 {name: 明文 或 None}
    """
    out = {k: None for k in slots}
    live = {k: v for k, v in slots.items() if _ok(v or 0)}
    if not live:
        return out
    # 轮1：slot+0x10 → inner
    b1 = _Ctx(rd)
    for k, v in live.items():
        b1.q64('in_' + k, v + 0x10)
    b1.flush()
    inner = {k: b1.q('in_' + k) for k in live}
    inner = {k: v for k, v in inner.items() if _ok(v)}
    if not inner:
        return out
    # 轮2：inner 的 m_value 数组 / m_xor_key / m_index
    b2 = _Ctx(rd)
    for k, v in inner.items():
        b2.q64('arr_' + k, v + 0x10)
        if is_long:
            b2.s64('key_' + k, v + 0x18)
            b2.i32('idx_' + k, v + 0x20)
        else:
            b2.i32('key_' + k, v + 0x18)
            b2.i32('idx_' + k, v + 0x1c)
    b2.flush()
    # 轮3：数组元素
    b3 = _Ctx(rd)
    want = {}
    for k, v in inner.items():
        arr = b2.q('arr_' + k)
        key = b2.s('key_' + k)
        idx = b2.i('idx_' + k)
        if not _ok(arr) or key is None or idx is None or not (0 <= idx < 64):
            continue
        want[k] = (arr, key, idx)
        if is_long:
            b3.s64('raw_' + k, arr + 0x20 + idx * 8)
        else:
            b3.i32('raw_' + k, arr + 0x20 + idx * 4)
    if not want:
        return out
    b3.flush()
    for k, (arr, key, idx) in want.items():
        raw = b3.s('raw_' + k) if is_long else b3.i('raw_' + k)
        if raw is None:
            continue
        v = raw ^ key
        if is_long and v >= 0x8000000000000000:
            v -= 1 << 64
        elif not is_long and v >= 0x80000000:
            v -= 1 << 32
        out[k] = v
    return out


def _tss(rd, slot, is_long=True):
    """TSS 加密槽 → 明文。返回 None 表示读不到。

    结构（panel_stats.py:340-353 实测）：
      KHTssSdtLongSlot +0x10 → TssSdtLongSlot { m_value@0x10 Int64[],
                                                m_xor_key@0x18 Int64,
                                                m_index@0x20 Int32 }
      il2cpp 数组：+0x18 length，+0x20 起元素；value = arr[idx] ^ key
    ⚠ Long 槽 index 在 0x20，Int 槽在 0x1c —— 混用读出「看着像数」的垃圾。
    """
    if not _ok(slot or 0):
        return None
    try:
        b = _Ctx(rd)
        b.q64('inner', slot + 0x10)
        b.flush()
        inner = b.q('inner')
        if not _ok(inner):
            return None
        b2 = _Ctx(rd)
        b2.q64('arr', inner + 0x10)
        if is_long:
            b2.s64('key', inner + 0x18)
            b2.i32('idx', inner + 0x20)
        else:
            b2.i32('key', inner + 0x18)
            b2.i32('idx', inner + 0x1c)
        b2.flush()
        arr = b2.q('arr')
        key = b2.s('key')
        idx = b2.i('idx')
        if not _ok(arr) or key is None or idx is None or not (0 <= idx < 64):
            return None
        b3 = _Ctx(rd)
        if is_long:
            b3.s64('raw', arr + 0x20 + idx * 8)
        else:
            b3.i32('raw', arr + 0x20 + idx * 4)
        b3.flush()
        raw = b3.s('raw') if is_long else b3.i('raw')
        if raw is None:
            return None
        v = raw ^ key
        if is_long and v >= 0x8000000000000000:
            v -= 1 << 64
        elif not is_long and v >= 0x80000000:
            v -= 1 << 32
        return v
    except Exception:
        return None


# ---------------------------------------------------------------- 真血量表
# 2026-12-13：TSS 链（ai+0x1c0 → slot → inner → arr[idx]^key）解出来的 hp 恒等于
# maxhp，是死值。真血量在共享的 fighter table 里（见 runtime/hp_true.py）。
# _HP_TBL = {'self': base, 'opp': base, 'pm': (self_pm, opp_pm), 'n': int}
_HP_TBL = {}


def _hp_tbl_ensure(rd, out):
    """保证 _HP_TBL 指向当前这一局的 fighter table，并把 hp/hp_ratio 覆盖成真值。

    每帧成本 = 4 个 i32 批读（校验 + 读 cur/max）。表失效时重建一次（~3 s）。
    """
    spm = out['self'].get('pm') or 0
    opm = out['opp'].get('pm') or 0
    if not (_ok(spm) and _ok(opm)):
        return
    cached_pm = _HP_TBL.get('pm')
    if cached_pm != (spm, opm) or not _HP_TBL.get('self') or not _HP_TBL.get('opp'):
        import hp_true as _HT
        # ★ 2026-12-13：优先走 arena 相对偏移缓存（0.06 s），失效才全扫（3.3 s）。
        try:
            _ar = _LR.get('c').arena() if _LR.get('c') else 0
        except Exception:
            _ar = 0
        t = _HT.find_cached(rd, spm, opm, arena=_ar,
                            pid=(_LR.get('c').pid if _LR.get('c') else 0))
        _HP_TBL.clear()
        _HP_TBL.update({'self': t.get('self') or 0, 'opp': t.get('opp') or 0,
                        'pm': (spm, opm), 'n': t.get('n') or 0})
    # 校验：表还在、+0xC8 还指向对应的 pm（复位/换局会让表内容换宿主）
    chk = []
    for nm in ('self', 'opp'):
        b = _HP_TBL.get(nm) or 0
        chk.append(b)
        out[nm]['hp_tbl'] = b or None
    if not all(_ok(b) for b in chk):
        return
    lo, hi = rd.read_i32([chk[0] + 0xC8, chk[0] + 0xC8 + 4])
    s_pm = (lo & 0xFFFFFFFF) | ((hi & 0xFFFFFFFF) << 32)
    lo2, hi2 = rd.read_i32([chk[1] + 0xC8, chk[1] + 0xC8 + 4])
    o_pm = (lo2 & 0xFFFFFFFF) | ((hi2 & 0xFFFFFFFF) << 32)
    ok_s = (s_pm == spm and o_pm == opm)
    if not ok_s:
        # 表被换宿主 → 作废，下一帧重建（只重建一次，不在这里递归）
        _HP_TBL.clear()
        return
    for nm in ('self', 'opp'):
        b = _HP_TBL[nm]
        cur, mx = rd.read_i32([b + 0x18, b + 0x20])
        d = out[nm]
        if mx and mx > 0 and 0 <= cur <= mx:
            d['hp'] = cur
            d['hp_max_true'] = mx
            r_ = float(cur) / float(mx)
            d['hp_ratio'] = 0.0 if r_ < 0 else (1.0 if r_ > 1 else r_)
            d['hp_src'] = 'table'


def read(with_cd=True, snap=None):
    """返回 {'ok','frame','self':{...},'opp':{...},'pid'}。"""
    c = reader()
    rd = c.rd

    # ---- 第一轮：clock 帧号 + actor→pm + actor→tf ----
    b = _Ctx(rd)
    for nm in ('self', 'opp'):
        a = c.actors.get(nm) or 0
        clk = c.q8(a + A_CLOCK) if _ok(a) else 0
        b.i32('fr_' + nm, (clk + CLK_FRAME) if _ok(clk) else 0)
    for nm in ('self', 'opp'):
        a = c.actors.get(nm) or 0
        b.q64('pm_' + nm, (a + A_MODEL) if _ok(a) else 0)
    for nm in ('self', 'opp'):
        a = c.actors.get(nm) or 0
        b.q64('tf_' + nm, (a + A_TF) if _ok(a) else 0)
    b.flush()
    pm = {nm: b.q('pm_' + nm) for nm in ('self', 'opp')}
    tf = {nm: b.q('tf_' + nm) for nm in ('self', 'opp')}
    fr = {nm: b.i('fr_' + nm) for nm in ('self', 'opp')}

    # ---- 第二轮：pm→AttributeInfo；pm 上的动作字段；tf 上的 9 槽 ----
    b2 = _Ctx(rd)
    ai = {}
    for nm in ('self', 'opp'):
        b2.q64('ai_' + nm, (pm[nm] + ATTR_INFO) if _ok(pm[nm]) else 0)
    b2.flush()
    ai = {nm: b2.q('ai_' + nm) for nm in ('self', 'opp')}

    b3 = _Ctx(rd)
    for nm in ('self', 'opp'):
        p = pm[nm]
        if not _ok(p):
            continue
        b3.i32('aid_' + nm, p + P_AID)
        b3.i32('prev_' + nm, p + P_PREV)
        b3.i32('atk_' + nm, p + P_ATK)
        b3.i32('canmove_' + nm, p + P_CANMOVE)
        b3.i32('dead_' + nm, p + P_DEAD)
        b3.i32('restype_' + nm, p + P_RESTYPE)
        t = ai[nm]
        if _ok(t):
            b3.q64('tsshp_' + nm, t + A_TSS_HP)
            b3.s64('maxhp_' + nm, t + A_MAXHP)
            b3.i32('mp_' + nm, t + A_MP)
            b3.i32('maxmp_' + nm, t + A_MAXMP)
        f = tf[nm]
        if _ok(f):
            for i in range(9):
                b3.q64('tf%d_%s' % (i, nm), f + TF_SLOTS + i * 16)
    b3.flush()

    out = {'ok': False, 'pid': c.pid, 'ts': time.time(), 'frames': fr,
           'self': {}, 'opp': {}}
    for nm in ('self', 'opp'):
        d = {'actor': c.actors.get(nm), 'pm': pm[nm], 'ai': ai[nm], 'tf': tf[nm],
             'frame': fr[nm]}
        d['aid'] = b3.i('aid_' + nm)
        d['prev'] = b3.i('prev_' + nm)
        d['atk'] = b3.i('atk_' + nm)
        d['canmove'] = b3.i('canmove_' + nm)
        d['dead'] = b3.i('dead_' + nm)
        d['restype'] = b3.i('restype_' + nm)
        d['maxhp'] = b3.s('maxhp_' + nm)
        d['mp'] = b3.i('mp_' + nm)
        d['maxmp'] = b3.i('maxmp_' + nm)
        d['tss_hp_slot'] = b3.q('tsshp_' + nm)
        sl = [b3.q('tf%d_%s' % (i, nm)) for i in range(9)]
        sl = [v - (1 << 64) if v >= 0x8000000000000000 else v for v in sl]
        # 9 槽是按 16 字节步长排的 Q32.32：读到的 8 字节里 lo 在前、hi 在后
        vals = []
        for i in range(9):
            u = sl[i] & 0xFFFFFFFFFFFFFFFF
            lo = u & 0xFFFFFFFF
            hi = (u >> 32) & 0xFFFFFFFF
            if hi >= 0x80000000:
                hi -= 1 << 32
            vals.append(hi + lo / 4294967296.0)
        d['slots'] = vals
        d['pos'] = (vals[0], vals[1], vals[2]) if _ok(tf[nm]) else None
        d['hp'] = None
        d['hp_ratio'] = None
        out[nm] = d
    # 双方血量一起解（3 轮批读，共 ≈1.6 ms）
    hpv = _tss_many(rd, {nm: out[nm].get('tss_hp_slot') for nm in ('self', 'opp')},
                    is_long=True)
    for nm in ('self', 'opp'):
        d = out[nm]
        hp = hpv.get(nm)
        if hp is None or d.get('maxhp') is None or d['maxhp'] <= 0:
            hp = None
        d['hp'] = hp
        d['hp_ratio'] = (float(hp) / float(d['maxhp'])) if hp is not None else None
        d['hp_src'] = 'tss'

    # ★★ 2026-12-13：上面那条 TSS 链解出来的 **恒等于 maxhp**（实测打掉 11% 血
    #    也不变），是死值。真血量在独立的 fighter table（见 runtime/hp_true.py）。
    #    这里用模块级缓存：首次（或 pm 变了）花 ~3 s 扫一遍，之后每帧只多 4 个
    #    i32 批读做有效性复核。表失效（+0xC8 != pm）就重建一次。
    try:
        _hp_tbl_ensure(rd, out)
    except Exception as _e:
        out['hp_tbl_why'] = str(_e)

    if snap is None and with_cd:
        snap = c.read()
    if snap and snap.get('ok'):
        for nm in ('self', 'opp'):
            out[nm]['cd'] = snap.get(nm) or {}
        out['ok'] = True
        out['cd_frame'] = snap.get('frame')
    else:
        for nm in ('self', 'opp'):
            out[nm]['cd'] = {}
        out['ok'] = _ok(pm['self']) and _ok(pm['opp'])
        out['cd_why'] = (snap or {}).get('why')
    a = out['self'].get('pos')
    o = out['opp'].get('pos')
    if a and o:
        dx = a[0] - o[0]
        dz = (a[2] - o[2]) * (2 ** 0.5)
        out['dist'] = (dx * dx + dz * dz) ** 0.5
    out['frame'] = out['self'].get('frame')
    return out


def _main():
    n = 40
    s = read()          # 预热：首帧含 resolve（冷启动 0.2~11 s）
    t0 = time.time()
    for _ in range(n):
        s = read()
    dt = (time.time() - t0) / n * 1000
    print('per-frame %.2f ms  ok=%s  frame=%s  dist=%s' % (
        dt, s.get('ok'), s.get('frame'), None if s.get('dist') is None else round(s['dist'], 3)))
    for nm in ('self', 'opp'):
        d = s[nm]
        print('%s aid=%s prev=%s atk=%s dead=%s canmove=%s restype=%s hp=%s/%s(%s) mp=%s/%s' % (
            nm, d.get('aid'), d.get('prev'), d.get('atk'), d.get('dead'),
            d.get('canmove'), d.get('restype'), d.get('hp'), d.get('maxhp'),
            None if d.get('hp_ratio') is None else round(d['hp_ratio'], 4),
            d.get('mp'), d.get('maxmp')))
        p = d.get('pos')
        print('   pos', None if not p else tuple(round(x, 3) for x in p))
        for sl in SLOTS:
            v = (d.get('cd') or {}).get(sl)
            if v:
                print('   %-7s total=%-5s left=%-5s sec=%-6s ready=%s why=%s' % (
                    sl, v.get('total'), v.get('left'), round(v.get('sec') or 0, 2),
                    v.get('ready'), v.get('why')))


if __name__ == '__main__':
    _main()
