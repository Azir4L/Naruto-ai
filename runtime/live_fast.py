# -*- coding: utf-8 -*-
"""live_fast.py —— 产品化「两轮批读」整帧快照（真人对局用的低延迟读法）

与 live_read.read() **同输出结构**，但把指针链解析搬到一次 build()：
  build()  一局只跑一次：cd_live.resolve() 拿到 actors/chains，再解析
           pm / tf / clock / AttributeInfo / HP 的 TSS inner，以及每个
           SkillModel 上 d/last/cd 三个 TSS inner（共 ~50 个静态地址）。
  frame()  每帧只做 **2 轮 read_i32 批读**：
           轮1 = 全部固定标量 + tf 9 槽 + 全部 TSS 的 (arr, key, idx)
           轮2 = HP 明文 + 37 个 CD 明文（值地址由轮1 的 idx 决定）

实测（pid 21803，练习场，2026-12-12 21:4x）：
  live_read.read()   167.8 ms/帧（12 次 fetch / 27 dd / 148 KB）
  live_fast.frame()   49.4 ms/帧（ 3 次 fetch / 26 dd / 104 KB）
  调大 BATCH_MAX 后目标 2 次 fetch。

用法：
    import live_fast as LF
    f = LF.Fast(); f.build()
    while True:
        st = f.frame()
        if not st['ok']:
            f.build()          # 换回合 / 换对手 / 复位 → 地址全废
            continue
        st['self']['cd']['skill1']['sec']

★ 纪律
  * build() 必须一局只做一次（2~3 s，含 cd_live.resolve）。
  * frame() 的轮1 地址表是静态的，轮2 每帧现算 —— 不要缓存值地址，
    TSS 的 m_index 是轮转游标（cd_live.py:480 的注释）。
  * 任一地址 _ok() 失败就让 frame() 返回 ok=False，交给调用方重建，
    **绝不用 0 地址硬读**（会读到低地址空洞，出毒值）。
"""
import os
import struct
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

FPS = 30.0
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
P_ORB = 0x60        # KHTssSdtIntSlot 奥义点（当前）
P_ORB_MAX = 0x68    # 同上（上限 4）
TSS_INN = 0x10      # slot 对象 -> inner
CLK_FRAME = 0x44
TF_SLOTS = 0x20
SLOTS = ('attack', 'skill1', 'skill2', 'skill3', 'ult',
         'scroll', 'summon', 'sub', 'sub2')
TOXIC = 0x7BADBAD
PM_FIELDS = (('aid', P_AID), ('prev', P_PREV), ('atk', P_ATK),
             ('canmove', P_CANMOVE), ('dead', P_DEAD), ('restype', P_RESTYPE))


def _ok(a):
    return 0x1000 < (a or 0) < 0x7FFFFFFFF000


def _u64(lo, hi):
    if lo is None or hi is None:
        return 0
    return ((hi & 0xFFFFFFFF) << 32) | (lo & 0xFFFFFFFF)


def _s64(lo, hi):
    v = _u64(lo, hi)
    return v - (1 << 64) if v >= 0x8000000000000000 else v


def _q32(lo, hi):
    """Q32.32 -> float（Transform 槽的格式：hi 是整数部分、lo 是小数）。"""
    u = _u64(lo, hi)
    a = u & 0xFFFFFFFF
    b = (u >> 32) & 0xFFFFFFFF
    if b >= 0x80000000:
        b -= 1 << 32
    return b + a / 4294967296.0


# ★ 2026-12-19：新版新忍者（90557 等）的 TSS cd 槽会读出毒值（26230/92022/1333763222…）。
# 全量 311,357 行实测：合法 total 最大值 1380（scroll 46 s@30fps），毒值最小 7462。
# 超过 CD_MAX_FRAMES 的 total 一律视为被污染，回落到 d，再不行按「无 CD/就绪」处理。
CD_MAX_FRAMES = 1800


def _clean_total(cd, d):
    for v in (cd, d):
        try:
            v = int(v or 0)
        except Exception:
            v = 0
        if 0 < v <= CD_MAX_FRAMES:
            return v
    return 0


def judge(d, last, cd, frame):
    """与 cd_live._judge 完全同口径（复制一份，避免循环 import）。"""
    raw_tot = cd if (cd and cd > 0) else (d if (d and d > 0) else 0)
    poisoned = raw_tot is not None and raw_tot > CD_MAX_FRAMES
    tot = _clean_total(cd, d)
    if poisoned and tot <= 0:
        return {'total': 0, 'left': 0, 'sec': 0.0, 'ready': True,
                'used': None, 'why': 'poison'}
    if tot <= 0:
        return {'total': 0, 'left': 0, 'sec': 0.0, 'ready': True,
                'used': None, 'why': 'no-cd'}
    if last is None:
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': False,
                'used': None, 'why': 'no-last'}
    if last < 0:
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': True,
                'used': None, 'why': 'never-used'}
    if not frame or last > frame:
        # ★ 2026-12-12：复位/换回合后 clk 帧号会掉回小值（实测 frame=498 对
        #   last=3457），此时 left 会算成负数极限值（曾抛 TypeError / 也得过
        #   left=3159/total=30 的荒唐值）。判 unsynced（当作就绪）比瞎算安全。
        return {'total': tot, 'left': 0, 'sec': 0.0, 'ready': True,
                'used': None, 'why': 'unsynced'}
    left = tot - (frame - last)
    if left < 0:
        left = 0
    return {'total': tot, 'left': left, 'sec': left / FPS, 'ready': left <= 0,
            'used': last, 'why': 'run' if left > 0 else 'done'}


class Fast(object):
    """一局一次 build + 每帧 2 轮批读。"""

    def __init__(self, pid=None, verbose=False):
        self.pid = int(pid) if pid else 0
        self.verbose = verbose
        self.cd = None            # cd_live.CD 实例
        self.rd = None
        self.T = None             # 静态地址表
        self.built_at = 0.0
        self.frames_ok = 0
        self.frames_bad = 0
        self.frames_soft = 0      # 走过 _read_soft 降级路径的次数（诊断）
        self.last_ms = 0.0
        self.cd_inn_rebind = 0    # ★ 2026-12-19：CD 槽的 inn 被重绑的次数（诊断）
        self.cd_key_chg = 0       # ★ 2026-12-19：CD 槽 XOR key 每帧现读后变化的次数
        self.cd_last_rebind = 0.0

    # ------------------------------------------------------------ build
    def build(self, verbose=None, pms=None, scene=0):
        """解析静态地址表。

        pms/scene（★ 2026-12-13 13:2x 新增）：实战（PVP）里 resolve 的 scene 快链与
        locate 扫描都会 scan-miss，唯一的活路是先用 fp1 指纹扫出 fighter table，
        从 table+0xC8 拿 PlayerModel 指针，再走 cd_live.from_pms 建链。调用方把
        这两侧 pm 传进来即可，本函数完全不扫内存。
        """
        v = self.verbose if verbose is None else verbose
        import live_read as LR
        t0 = time.time()
        c = LR.reader(pms=pms, scene=scene)  # pms 给定时零扫描；否则内含 resolve
        rd = c.rd
        self.cd, self.rd, self.pid = c, rd, c.pid
        T = {'cd': []}
        for nm in ('self', 'opp'):
            a = c.actors.get(nm) or 0
            s = {'actor': a, 'pm': 0, 'tf': 0, 'clk': 0, 'ai': 0,
                 'hp_slot': 0, 'hp_inner': 0,
                 'orb_slot': 0, 'orb_inn': 0,
                 'orbmax_slot': 0, 'orbmax_inn': 0}
            if _ok(a):
                s['pm'] = self._q8(a + A_MODEL)
                s['tf'] = self._q8(a + A_TF)
                s['clk'] = self._q8(a + A_CLOCK)
            if _ok(s['pm']):
                s['ai'] = self._q8(s['pm'] + ATTR_INFO)
                for k, off in (('orb', P_ORB), ('orbmax', P_ORB_MAX)):
                    sl = self._q8(s['pm'] + off)
                    s[k + '_slot'] = sl
                    s[k + '_inn'] = self._q8(sl + TSS_INN) if _ok(sl) else 0
            if _ok(s['ai']):
                s['hp_slot'] = self._q8(s['ai'] + A_TSS_HP)
                if _ok(s['hp_slot']):
                    s['hp_inner'] = self._q8(s['hp_slot'] + 0x10)
            T[nm] = s
        # ★ 2026-12-13：真正的当前血量不在 ai+TSS 那条链（解出来恒等于 maxhp），
        #   在独立的 fighter table 里（base+0x18 / base+0x20，用 base+0xC8 的
        #   PlayerModel 指针判敌我）。find() 走 nrthunt 全盘 exact 扫，约 3 s，
        #   一局只做一次，正好放在 build() 里。
        try:
            import hp_true as _HT
            # ★ 2026-12-13：先走 arena 相对偏移缓存（≈0.06 s），失效才回落 nrthunt 全扫（3.3 s）。
            try:
                _ar = c.arena()
            except Exception:
                _ar = 0
            T['arena'] = _ar
            _t = _HT.find_cached(rd, T['self']['pm'], T['opp']['pm'],
                                 arena=_ar, pid=self.pid, no_scan=True)
            T['hp_tbl'] = {'self': _t.get('self') or 0,
                           'opp': _t.get('opp') or 0}
            T['hp_tbl_n'] = _t.get('n') or 0
            if T['hp_tbl_n'] != 2 and os.environ.get('NRT_HP_LOCAL', '0') == '1':
                try:
                    _hints = []
                    for _sn in ('self', 'opp'):
                        _sd = T[_sn]
                        for _k in ('actor', 'pm', 'tf', 'clk', 'ai', 'hp_inner',
                                   'hp_slot', 'orb_inn', 'orbmax_inn'):
                            if _sd.get(_k):
                                _hints.append(_sd[_k])
                    _tl = _HT.find_local_hint(rd, self.pid, T['self']['pm'], T['opp']['pm'],
                                              _hints, arena=_ar, verbose=bool(v))
                    if _tl.get('n'):
                        T['hp_tbl'] = {'self': _tl.get('self') or T['hp_tbl'].get('self') or 0,
                                       'opp': _tl.get('opp') or T['hp_tbl'].get('opp') or 0}
                        T['hp_tbl_n'] = _tl.get('n') or 0
                        T['hp_tbl_how'] = _tl.get('how')
                except Exception as _e2:
                    T['hp_tbl_why'] = str(_e2)
        except Exception as _e:
            T['hp_tbl'] = {'self': 0, 'opp': 0}
            T['hp_tbl_n'] = -1
            T['hp_tbl_why'] = str(_e)
        for nm in ('self', 'opp'):
            for slot, d in (c.chains.get(nm) or {}).items():
                for k in ('d', 'last', 'cd'):
                    e = d.get(k)
                    if e:
                        sm = d.get('sm') or 0
                        # ★ 2026-12-19：槽地址 sm+off（off 按 k 取），每帧从这里重走
                        #   sm+off -> sp -> inn；游戏重绑 inner 时跟着换，毒值根因见 STATE
                        off = {'d': 0x198, 'last': 0x1c0, 'cd': 0x1c8}[k]
                        T['cd'].append({'nm': nm, 'slot': slot, 'k': k,
                                        'inn': e[0], 'key': e[1],
                                        'sm_addr': sm + off if _ok(sm) else 0})
        T['n_cd'] = len(T['cd'])
        self.T = T
        self.built_at = time.time()
        if v:
            for nm in ('self', 'opp'):
                s = T[nm]
                print('  %s actor=%#x pm=%#x tf=%#x clk=%#x ai=%#x hp_in=%#x hp_tbl=%#x'
                      % (nm, s['actor'], s['pm'], s['tf'], s['clk'], s['ai'],
                         s['hp_inner'], T['hp_tbl'][nm]))
            print('  CD 槽位 %d 个  build %.0f ms'
                  % (T['n_cd'], (time.time() - t0) * 1000))
        return T

    def _q8(self, addr):
        if not _ok(addr):
            return 0
        lo, hi = self.rd.read_i32([addr, addr + 4])
        return _u64(lo, hi)

    def _read_soft(self, addrs, chunk=24):
        """批量读，但不再整批抛。

        ★ 2026-12-13 07:0x：根因实测（.tmp/_hbr_probe.py）。
          DdReader.read_i32 遇到任一地址不可读就整批抛；而第 2 轮批读里混着
          CD 的「值地址」（arr+0x20+idx*4）。换对手/换回合后 CD 链里残留的
          arr 可能已经被复用成浮点数（实测首个坏地址 0x41200020 = 20.0f），
          于是**一个坏 CD 地址就杀掉整帧**：

              frame(with_cd=True)  -> ok=False  why='r2:DdReader: 2/20 个地址取不到'
              frame(with_cd=False) -> ok=True   （同一时刻）

          后果链：_live_snap() 用默认 with_cd=True -> 拿不到快照 -> 返 None ->
          env._live 恒 None -> observe() 走 noslow 早退返回全 NaN -> obs42 连锁缺列
          （.cap/hteach-hb13.jsonl 后 500 拍）。而 _hb_probe 用 with_cd=False，
          心跳看着一切正常 => 永不重建。
        三级降级：整批 -> 24 块 -> 6 块 -> 单条；失败槽填 None，让下游按缺失处理。
        """
        if not addrs:
            return []
        rd = self.rd
        try:
            return rd.read_i32(addrs)
        except Exception:
            pass
        self.frames_soft += 1
        out = [None] * len(addrs)
        for step in (chunk, 6):
            bad = [i for i, v in enumerate(out) if v is None]
            if not bad:
                break
            for k in range(0, len(bad), step):
                idxs = bad[k:k + step]
                sub = [addrs[i] for i in idxs]
                try:
                    got = rd.read_i32(sub)
                except Exception:
                    continue
                for i, v in zip(idxs, got):
                    out[i] = v
        for i, v in enumerate(out):
            if v is None:
                try:
                    out[i] = rd.read_i32([addrs[i]])[0]
                except Exception:
                    out[i] = None
        return out

    def _refresh_cd_inns(self, cds=None):
        """★ 2026-12-19：每帧从 sm+off 重走 sp -> inn；inn 变了就更新 T['cd']。

        90557 等新版忍者：SkillModel 的 TSS 槽会指向新的 inner（旧 inner 释放复用），
        缓存的 inn 之后每帧解出垃圾值（26230/92022/1333763222…）。sm_addr 在 build()
        时已存下；这里两跳 q8 批读（_read_soft，失败保留旧值），不改帧节奏。
        """
        T = self.T
        cds = cds if cds is not None else (T.get('cd') if T else None)
        if not cds:
            return 0
        sps = self._q8_many([e.get('sm_addr') or 0 for e in cds])
        inns = self._q8_many([sp + TSS_INN if _ok(sp) else 0 for sp in sps])
        changed = 0
        for e, inn in zip(cds, inns):
            if _ok(inn) and inn != e['inn']:
                e['inn'] = inn
                changed += 1
        if changed:
            self.cd_inn_rebind += changed
            self.cd_last_rebind = time.time()
        return changed

    def _q8_many(self, addrs):
        out = [0] * len(addrs)
        req, idx = [], []
        for i, a in enumerate(addrs):
            if _ok(a):
                idx.append(i)
                req.extend((a, a + 4))
        if not req:
            return out
        # 每次至少 2 个地址（lo/hi）→ 用 _read_soft（整批失败会逐块/逐条降级）。
        # 2026-12-19：之前误写成 `len(req) > 24` 才走 _read_soft，2 个地址走整批直接抛 None。
        v = self._read_soft(req) if len(req) > 8 else self._read_i32_soft(req)
        for j, i in enumerate(idx):
            lo, hi = v[j * 2], v[j * 2 + 1]
            if lo is not None and hi is not None:
                out[i] = _u64(lo, hi)
        return out

    def _read_i32_soft(self, addrs):
        """小批量读，失败逐条降级为 None（不抛）。"""
        if not addrs:
            return []
        try:
            return list(self.rd.read_i32(addrs))
        except Exception:
            pass
        out = []
        for a in addrs:
            try:
                out.append(self.rd.read_i32([a])[0])
            except Exception:
                out.append(None)
        return out

    def alive(self):
        if not self.T:
            return False
        return self._q8(self.T['self']['actor'] + A_MODEL) != 0 or True

    # ------------------------------------------------------------ frame
    def frame(self, with_cd=True):
        """一轮 = 2 次 read_i32。返回结构与 live_read.read() 对齐。"""
        T = self.T
        if not T:
            raise RuntimeError('live_fast: 先 build()')
        rd = self.rd
        t0 = time.time()
        # ★ 2026-12-14 16:5x（闪退修复）：整帧共用同一个 /proc/PID/mem fd，
        #   两轮读合计只 open 一次（旧实现每条 dd 各自 open，每帧几十次）。
        _fd_scoped = hasattr(rd, '_fetch_fd')
        if _fd_scoped:
            try:
                rd.fd_scope()
            except Exception:
                _fd_scoped = False
        try:
            return self._frame_body(with_cd)
        finally:
            if _fd_scoped:
                try:
                    rd.fd_release()
                except Exception:
                    pass

    def _frame_body(self, with_cd):
        T = self.T
        if not T:
            raise RuntimeError('live_fast: 先 build()')
        rd = self.rd
        t0 = time.time()
        # ---------- 轮1：静态地址 ----------
        A, P = [], []

        def put(addr, key):
            A.append(addr)
            P.append(key)

        _need_tss = {}
        for nm in ('self', 'opp'):
            _tb = (T.get('hp_tbl') or {}).get(nm) or 0
            _need_tss[nm] = not _ok(_tb)
        for nm in ('self', 'opp'):
            s = T[nm]
            if _ok(s['clk']):
                put(s['clk'] + CLK_FRAME, ('fr', nm))
            p = s['pm']
            if _ok(p):
                for k, off in PM_FIELDS:
                    put(p + off, (k, nm))
            ai = s['ai']
            if _ok(ai):
                put(ai + A_MP, ('mp', nm))
                put(ai + A_MAXMP, ('maxmp', nm))
                put(ai + A_MAXHP, ('maxhp.lo', nm))
                put(ai + A_MAXHP + 4, ('maxhp.hi', nm))
            f = s['tf']
            if _ok(f):
                for i in range(9):
                    put(f + TF_SLOTS + i * 16, ('tf%d.lo' % i, nm))
                    put(f + TF_SLOTS + i * 16 + 4, ('tf%d.hi' % i, nm))
            for k in ('orb', 'orbmax'):
                inn = s.get(k + '_inn') or 0
                if _ok(inn):
                    put(inn + 0x10, (k + '.lo', nm))
                    put(inn + 0x14, (k + '.hi', nm))
                    put(inn + 0x18, (k + '.key', nm))
                    put(inn + 0x1c, (k + '.idx', nm))
            # ★ 2026-12-14 20:3x：hp_tbl 可用时不再读旧 TSS 血链（恒等于 maxhp，仅诊断），
            #   每拍省 10~14 个地址（~5 个页）。
            hi_ = s['hp_inner'] if _need_tss[nm] else 0
            if _ok(hi_):
                put(hi_ + 0x10, ('hparr.lo', nm))
                put(hi_ + 0x14, ('hparr.hi', nm))
                put(hi_ + 0x18, ('hpkey.lo', nm))
                put(hi_ + 0x1c, ('hpkey.hi', nm))
                put(hi_ + 0x20, ('hpidx', nm))
            # ★ fighter table 里的真血量（见 hp_true.py）
            tb = (T.get('hp_tbl') or {}).get(nm) or 0
            if _ok(tb):
                put(tb + 0x18, ('hpt.cur', nm))
                put(tb + 0x20, ('hpt.max', nm))
        cds = T['cd']
        if with_cd and cds:
            # ★ 2026-12-19：先跟随 sm+off -> sp -> inn，游戏重绑过 inner 的槽换新地址
            #   （旧 inn 被释放复用 → 解密出毒值 26230/92022…）。只多两跳批读。
            self._refresh_cd_inns(cds)
            for i, e in enumerate(cds):
                inn = e['inn']
                put(inn + 0x10, ('car.lo', i))
                put(inn + 0x14, ('car.hi', i))
                put(inn + 0x18, ('ckey', i))
                put(inn + 0x1c, ('cidx', i))
        v1 = self._read_soft(A) if A else []
        if A and len(v1) != len(A):
            self.frames_bad += 1
            return {'ok': False, 'why': 'r1-short:%d/%d' % (len(v1), len(A)),
                    'pid': self.pid}
        R = {}
        for i, key in enumerate(P):
            R[key] = v1[i]

        # ---------- 轮2：值地址依赖轮1 ----------
        A2, P2 = [], []

        def put2(addr, key):
            A2.append(addr)
            P2.append(key)

        for nm in ('self', 'opp'):
            for k in ('orb', 'orbmax'):
                arr = _u64(R.get((k + '.lo', nm)), R.get((k + '.hi', nm)))
                oidx = R.get((k + '.idx', nm))
                if not _ok(arr) or oidx is None or not (0 <= oidx < 64):
                    continue
                put2(arr + 0x20 + oidx * 4, (k + '.v', nm))
        for nm in ('self', 'opp'):
            hi_ = T[nm]['hp_inner']
            if not _need_tss[nm] or not _ok(hi_):
                continue
            arr = _u64(R.get(('hparr.lo', nm)), R.get(('hparr.hi', nm)))
            idx = R.get(('hpidx', nm))
            if not _ok(arr) or idx is None or not (0 <= idx < 64):
                continue
            put2(arr + 0x20 + idx * 8, ('hp.lo', nm))
            put2(arr + 0x20 + idx * 8 + 4, ('hp.hi', nm))
        if with_cd:
            for i, e in enumerate(cds):
                arr = _u64(R.get(('car.lo', i)), R.get(('car.hi', i)))
                idx = R.get(('cidx', i))
                if not _ok(arr) or idx is None or not (0 <= idx < 64):
                    continue
                put2(arr + 0x20 + idx * 4, ('cdv', i))
        # ★ 2026-12-13 07:0x：r2 里有 CD 值地址，一个坏地址不能让整帧失败
        #   （实测 hb13：with_cd=True 恒失败、with_cd=False 正常）。
        v2 = self._read_soft(A2) if A2 else []
        if A2 and len(v2) != len(A2):
            self.frames_bad += 1
            return {'ok': False, 'why': 'r2-short:%d/%d' % (len(v2), len(A2)),
                    'pid': self.pid}
        R2 = {}
        for i, key in enumerate(P2):
            R2[key] = v2[i]

        # ---------- 组装 ----------
        out = {'ok': True, 'pid': self.pid, 'ts': time.time(),
               'frames': {}, 'frame': None, 'self': {}, 'opp': {},
               'cd': {'self': {}, 'opp': {}}, 'built_at': self.built_at}
        for nm in ('self', 'opp'):
            s = T[nm]
            fr = R.get(('fr', nm))
            out['frames'][nm] = fr
            d = {'actor': s['actor'], 'pm': s['pm'], 'ai': s['ai'],
                 'tf': s['tf'], 'frame': fr}
            for k, _off in PM_FIELDS:
                d[k] = R.get((k, nm))
            d['maxhp'] = _s64(R.get(('maxhp.lo', nm)), R.get(('maxhp.hi', nm)))
            d['mp'] = R.get(('mp', nm))
            d['maxmp'] = R.get(('maxmp', nm))
            slots = []
            for i in range(9):
                slots.append(_q32(R.get(('tf%d.lo' % i, nm)),
                                  R.get(('tf%d.hi' % i, nm))))
            d['slots'] = slots
            d['pos'] = (slots[0], slots[1], slots[2]) if _ok(s['tf']) else None
            raw = _s64(R2.get(('hp.lo', nm)), R2.get(('hp.hi', nm)))
            kk = _s64(R.get(('hpkey.lo', nm)), R.get(('hpkey.hi', nm)))
            hp = raw ^ kk
            d['hp_tss'] = hp          # 旧链（恒等于 maxhp，保留仅作诊断）
            d['hp'] = hp
            d['hp_ratio'] = (float(hp) / float(d['maxhp'])
                             if d['maxhp'] and d['maxhp'] > 0 else None)
            d['hp_src'] = 'tss'
            # ★ 真血量优先（fighter table base+0x18 / +0x20）
            tc = R.get(('hpt.cur', nm))
            tm = R.get(('hpt.max', nm))
            if tc is not None and tm and tm > 0 and 0 <= tc <= tm:
                d['hp'] = tc
                d['hp_max_true'] = tm
                r_ = float(tc) / float(tm)
                d['hp_ratio'] = 0.0 if r_ < 0 else (1.0 if r_ > 1 else r_)
                d['hp_src'] = 'table'
            for k, ko in (('orb', 'orbs'), ('orbmax', 'orbs_max')):
                rv = R2.get((k + '.v', nm))
                kv = R.get((k + '.key', nm))
                d[ko] = (None if (rv is None or kv is None)
                         else ((rv & 0xFFFFFFFF) ^ (kv & 0xFFFFFFFF)))
            d['cd'] = {}
            out[nm] = d
        for i, e in enumerate(cds):
            raw = R2.get(('cdv', i))
            if raw is None:
                continue
            # ★ 2026-12-19：key 用本帧现读的 inn+0x18（重绑后 key 也会换）
            ky = R.get(('ckey', i))
            if ky is not None:
                ky = ky & 0xFFFFFFFF
                if ky != (e.get('key') or 0):
                    self.cd_key_chg += 1
                e['key'] = ky
            u = (raw & 0xFFFFFFFF) ^ (e['key'] & 0xFFFFFFFF)
            if u >= 0x80000000:
                u -= 0x100000000
            out['cd'][e['nm']].setdefault(e['slot'], {})[e['k']] = u
        for nm in ('self', 'opp'):
            f = out['frames'][nm]
            for slot in SLOTS:
                raw = out['cd'][nm].get(slot)
                if not raw:
                    continue
                out[nm]['cd'][slot] = judge(raw.get('d'), raw.get('last'),
                                            raw.get('cd'), f)
        out['cd_frame'] = out['frames']['self']
        out['frame'] = out['frames']['self']
        a, o = out['self'].get('pos'), out['opp'].get('pos')
        if a and o:
            dx = a[0] - o[0]
            dz = (a[2] - o[2]) * (2 ** 0.5)
            out['dist'] = (dx * dx + dz * dz) ** 0.5
        # 自检：actor 被销毁（回合结束/复位）时 pm 读回 0
        if not _ok(T['self']['pm']) or not _ok(out['self'].get('pm') or 0):
            out['ok'] = False
            out['why'] = 'pm-gone'
        self.frames_ok += 1
        self.last_ms = (time.time() - t0) * 1000.0
        return out

    def close(self):
        try:
            if self.rd:
                self.rd.close()
        except Exception:
            pass
        self.T = None


def _main():
    import time as _t
    f = Fast(verbose=True)
    f.build()
    s = f.frame()
    print('frame ok=%s frame=%s dist=%s' % (s.get('ok'), s.get('frame'),
          None if s.get('dist') is None else round(s['dist'], 3)))
    for nm in ('self', 'opp'):
        d = s[nm]
        print('%s hp=%s/%s pos=%s aid=%s dead=%s frame=%s'
              % (nm, d.get('hp'), d.get('maxhp'),
                 tuple(round(x, 2) for x in (d.get('pos') or (0, 0, 0))),
                 d.get('aid'), d.get('dead'), d.get('frame')))
        for sl in SLOTS:
            c = (d.get('cd') or {}).get(sl)
            if c:
                print('   %-7s total=%-5s left=%-5s sec=%-6.2f ready=%s why=%s'
                      % (sl, c['total'], c['left'], c['sec'], c['ready'],
                         c['why']))
    n = 40
    rd = f.rd
    rd.calls = 0
    rd.dds = 0
    rd.bytes_read = 0
    t0 = _t.time()
    for _ in range(n):
        f.frame()
    dt = (_t.time() - t0) / n * 1000
    print('FRAME %.1f ms  calls=%.2f dds=%.1f KB=%.1f'
          % (dt, rd.calls / float(n), rd.dds / float(n),
             rd.bytes_read / float(n) / 1024.0))
    import live_read as LR
    rd.calls = 0
    rd.dds = 0
    rd.bytes_read = 0
    t0 = _t.time()
    for _ in range(6):
        LR.read()
    print('LIVE_READ %.1f ms  calls=%.2f dds=%.1f KB=%.1f'
          % ((_t.time() - t0) / 6 * 1000, rd.calls / 6.0, rd.dds / 6.0,
             rd.bytes_read / 6.0 / 1024.0))


if __name__ == '__main__':
    _main()
