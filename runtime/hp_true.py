# -*- coding: utf-8 -*-
"""hp_true.py —— 从「fighter table」读真实当前血量（2026-12-13 打通）

背景：live_fast 原来走 ai+A_TSS_HP(0x1c0) → hp_slot → hp_inner → arr[idx] ^ key
这条路解出来的值 **恒等于 maxhp**（实测 3105960 从不变化），已被证否。
真正的当前血量在另一张独立结构（下称 fighter table）里：

    base + 0x0F8 = 124238      （常量指纹）
    base + 0x100 = 256         （常量指纹）
    base + 0x0C8 = PlayerModel 指针  ←★ 用它判敌我（不可用 0x198，这版游戏两表都是 1）
    base + 0x18  = 当前 HP     （会随掉血平滑变化）
    base + 0x20  = 最大 HP     （= 3105960）

查找方法：nrt_state.find_max_copies() 用 nrthunt --exact 3105960 拿到 591+ 个副本地址，
对每个 (addr-0x20) 批量读指纹筛出 2 张表，再用 +0xC8 的 PlayerModel 指针分敌我。

实测（pid=17475，练习场，侠隐佐助 vs 宇智波斑）：
    贴身 dist=0.000，连点技能一 3 次
    opp hp  3105960 → 2746238 → 2738768 → 2733788   （平滑掉血）
    self hp 恒 3105960
"""
import os
import sys

_HERE = os.path.dirname(os.path.abspath(__file__))
if _HERE not in sys.path:
    sys.path.insert(0, _HERE)

F_FP1 = 0x0F8
F_FP2 = 0x100
F_PM = 0xC8
F_CUR = 0x18
F_MAX = 0x20
FP1_VAL = 124238
FP2_VAL = 256
HP_FULL = 3105960


def _ro(rd, addr):
    lo, hi = rd.read_i32([addr, addr + 4])
    return (lo & 0xFFFFFFFF) | ((hi & 0xFFFFFFFF) << 32)


# ---- 零扫描快路：fighter table 相对 il2cpp arena 的偏移在「复位/回合重建」后稳定
#      实测（pid=17475）：复位前后 self=-0x1628887c0、opp=-0x1644217c0 完全一致。
#      所以只要 pid 没变，就能直接用 arena+offset 命中，省掉 nrthunt --exact 的 3.3 s。
OFF_CACHE = os.path.join(os.path.dirname(_HERE), 'models', 'hp_tbl_off.json')


def _off_all():
    """读出全部历史偏移记录，pid 匹配的排最前。返回 [{pid, arena, off}, ...]。"""
    try:
        import json
        with open(OFF_CACHE, 'r', encoding='utf-8') as f:
            d = json.load(f)
    except Exception:
        return []
    ent = d.get('entries') or ([d] if d.get('off') else [])
    return [e for e in ent if isinstance(e, dict) and e.get('off')]


def _off_save(pid, arena, tbl):
    """写回偏移缓存；**跨 pid 保留**（il2cpp arena 布局确定性，换进程后偏移大概率不变，
    每次命中都自证，失败自动回落全扫，所以留着猜是免费的）。"""
    try:
        import json, time as _t
        new = {'pid': pid, 'arena': arena,
               'off': {nm: (tbl[nm] - arena) for nm in ('self', 'opp')},
               'ts': _t.time()}
        ent = [e for e in _off_all() if int(e.get('pid', 0)) != int(pid)]
        ent.insert(0, new)
        ent = ent[:6]
        with open(OFF_CACHE, 'w', encoding='utf-8') as f:
            json.dump({'entries': ent}, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _mx_map(maxhp):
    """maxhp 允许 None / int / {'self':x,'opp':y}；统一成 dict 或 None。"""
    if not maxhp:
        return None
    if isinstance(maxhp, dict):
        return maxhp
    return {'self': int(maxhp), 'opp': int(maxhp)}


def find_fast(rd, arena, self_pm, opp_pm, pid=None, maxhp=None):
    """用缓存的 arena 相对偏移直接命中两张表；每个地址都自证（+0xC8/pm + 双指纹）。

    会依次尝试所有历史条目（含其他 pid 的），每条约 0.3 ms —— 因此换进程后
    只要 il2cpp 布局不变就能直接白嫖，布局变了也只是一次 0.3 ms 的失败。
    返回 {'self','opp','n','how'}；n==0 表示全部失效，调用方应回落 find()。
    """
    out = {'self': 0, 'opp': 0, 'n': 0, 'how': 'off-cache-miss'}
    if not arena:
        return out
    ent = _off_all()
    if not ent:
        return out
    ent.sort(key=lambda e: (0 if int(e.get('pid', 0)) == int(pid or 0) else 1,
                            -float(e.get('ts') or 0)))
    pms = {'self': self_pm, 'opp': opp_pm}
    mxs = _mx_map(maxhp)
    for e in ent:
        off = e.get('off') or {}
        if off.get('self') is None or off.get('opp') is None:
            continue
        tbl = {}
        good = True
        for nm in ('self', 'opp'):
            b = arena + int(off[nm])
            try:
                v = rd.read_i32([b + F_FP1, b + F_FP2, b + F_MAX, b + F_CUR])
                pm = _ro(rd, b + F_PM)
            except Exception:
                good = False
                break
            if v[0] != FP1_VAL or v[1] != FP2_VAL or pm != pms[nm]:
                good = False
                break
            if mxs and mxs.get(nm) and v[2] != mxs[nm]:
                good = False
                break
            tbl[nm] = b
        if good:
            out.update(tbl)
            out['n'] = 2
            out['how'] = 'off-cache'
            return out
    return out


def candidates(verbose=False):
    """返回所有满足指纹的 (base, cur, max) 候选。约 3.3 s（nrthunt 全盘 exact 扫）。"""
    import nrt_state as S
    cop = S.find_max_copies()
    if not cop:
        return []
    bases = sorted({int(a) - F_MAX for a in cop})
    return bases


def find_fp1(rd, self_pm, opp_pm, verbose=False, cop=None):
    """★ 2026-12-13 新增：用结构常量 F_FP1(124238) 作扫描锚点。

    与 find() 走同一条 nrthunt 全量扫、耗时相同（1.8~1.9 s），但候选只有 6 个
    而不是 614 个，且 **不依赖 maxHP 的值** —— 实战（好友切磋）里各忍者
    maxHP 互不相同、也不是 3105960，锚在 maxhp 上会直接扫空，锚在结构常量上不会。

    判据：+0xF8==124238 且 +0x100==256 且 +0xC8==某个 PlayerModel 指针。
    （+0x100 用来剔除撞上 124238 的浮点噪声，+0xC8 用来分敌我并剔除上局空壳。）
    """
    import nrt_state as S
    out = {'self': 0, 'opp': 0, 'n': 0, 'how': 'fp1'}
    if cop is None:
        try:
            cop = S.find_max_copies(FP1_VAL)
        except Exception as e:
            if verbose:
                print('[hp_true] fp1 扫描失败：%s' % (e,))
            return out
    if not cop:
        return out
    bases = sorted({int(a) - F_FP1 for a in cop})
    for b in bases:
        try:
            f1, f2 = rd.read_i32([b + F_FP1, b + F_FP2])
        except Exception:
            continue
        if f1 != FP1_VAL or f2 != FP2_VAL:
            continue
        try:
            pm = _ro(rd, b + F_PM)
        except Exception:
            continue
        if not pm:
            continue
        if self_pm and pm == self_pm and not out['self']:
            out['self'] = b
        elif opp_pm and pm == opp_pm and not out['opp']:
            out['opp'] = b
    out['n'] = (1 if out['self'] else 0) + (1 if out['opp'] else 0)
    if verbose:
        print('[hp_true] fp1 候选 %d 个 → self=%#x opp=%#x'
              % (len(bases), out['self'], out['opp']))
    return out


_LOCAL_TRIED = set()


def find_local_hint(rd, pid, self_pm, opp_pm, hints, arena=None, verbose=False):
    """低风险定位：只扫包含 actor/pm 线索的单个小 rw 段（<=32MB，1 次 open）。

    2026-12-15：实战/replay 重启后 off-cache 失效；全量 find_max_copies 会闪退，
    但 self.actor 所在 16MB 段单次 grep_fd 曾安全找到两张 fighter table。
    每个 (pid, arena) 只尝试一次，失败即返回 miss，不重复烧读量。"""
    out = {'self': 0, 'opp': 0, 'n': 0, 'how': 'local-seg-miss'}
    if not hints or not pid:
        return out
    key = (int(pid), int(arena or 0))
    if key in _LOCAL_TRIED:
        return out
    _LOCAL_TRIED.add(key)
    try:
        import struct as _st
        import fp_scan as _FP
        _segs = []
        _seen = set()
        _cand = []
        for _s in _FP.maps_rw(int(pid)):
            if int(_s['size']) > 160 * 1024 * 1024:
                continue
            for _h in hints:
                if _h and _s['lo'] <= int(_h) < _s['hi']:
                    if _s['lo'] not in _seen:
                        _seen.add(_s['lo'])
                        _cand.append(_s)
                    break
        _cand.sort(key=lambda s: int(s['size']))
        _budget = 160 * 1024 * 1024
        for _s in _cand:
            if _segs and int(_s['size']) > _budget:
                break
            _segs.append(_s)
            _budget -= int(_s['size'])
        if not _segs:
            if verbose:
                print('[hp_true] local-seg: no small rw segment for hints', flush=True)
            return out
        _FP.put_bytes(_st.pack('<i', FP1_VAL), _FP.PAT)
        _hits, _nseg, _opens = _FP.grep_fd(int(pid), _segs, to=45, verbose=verbose, guard=True)
        for _h in _hits:
            b = int(_h) - F_FP1
            try:
                f1, f2, mx, cur = rd.read_i32([b + F_FP1, b + F_FP2, b + F_MAX, b + F_CUR])
                pm = _ro(rd, b + F_PM)
                if verbose:
                    print('[hp_true] cand %#x f1=%s f2=%s mx=%s cur=%s pm=%#x'
                          % (b, f1, f2, mx, cur, pm), flush=True)
                if f1 != FP1_VAL or f2 != FP2_VAL or mx <= 0:
                    continue
            except Exception:
                continue
            if self_pm and pm == self_pm and not out['self']:
                out['self'] = b
            elif opp_pm and pm == opp_pm and not out['opp']:
                out['opp'] = b
        out['n'] = (1 if out['self'] else 0) + (1 if out['opp'] else 0)
        out['how'] = 'local-seg'
        if out['n'] == 2 and arena:
            _off_save(int(pid), int(arena), out)
        if verbose:
            print('[hp_true] local-seg hits=%d segs=%d self=%#x opp=%#x'
                  % (len(_hits), len(_segs), out['self'], out['opp']), flush=True)
    except Exception as _e:
        if verbose:
            print('[hp_true] local-seg failed: %s' % (_e,), flush=True)
        out['why'] = str(_e)
    return out


def find(rd, self_pm, opp_pm, verbose=False, maxhp=None):
    """用 PlayerModel 指针把两张 fighter table 分给 self / opp。

    先用 find_fp1()（结构常量锚点，与 maxHP 无关）；凑不齐再退回 maxhp 扫。
    maxhp: 实测最大血量（读 ai+0x1C8）。实战（好友切磋）里各忍者 maxHP 不同，
           不再是 3105960，必须由调用方传进来；None 时退回常量 HP_FULL。
    返回 {'self': base, 'opp': base, 'n': 命中表数}；分不出的一方为 0。
    """
    import nrt_state as S
    r0 = find_fp1(rd, self_pm, opp_pm, verbose=verbose)
    if r0.get('n') == 2:
        return r0
    mxs = _mx_map(maxhp)
    vals_to_scan = sorted({v for v in (mxs or {'self': HP_FULL}).values() if v}) or [HP_FULL]
    out = {'self': 0, 'opp': 0, 'n': 0, 'how': 'scan'}
    cop = []
    for _v in vals_to_scan:
        cop.extend(S.find_max_copies(_v))
    if not cop:
        return out
    bases = sorted({int(a) - F_MAX for a in cop})
    # 批量读指纹（每张表 4 个 i32）
    addrs = []
    for b in bases:
        addrs += [b + F_FP1, b + F_FP2, b + F_CUR, b + F_MAX]
    vals = rd.read_i32(addrs)
    hit = []
    for i, b in enumerate(bases):
        f1, f2, cur, mx = vals[i * 4:(i + 1) * 4]
        if f1 == FP1_VAL and f2 == FP2_VAL and mx in vals_to_scan:
            hit.append((b, cur, mx))
    out['n'] = len(hit)
    if verbose:
        print('[hp_true] 候选 %d 个，指纹命中 %d 张：%s'
              % (len(bases), len(hit), [(hex(b), c) for b, c, _ in hit]))
    for b, _c, _m in hit:
        try:
            pm = _ro(rd, b + F_PM)
        except Exception:
            continue
        if self_pm and pm == self_pm:
            out['self'] = b
        elif opp_pm and pm == opp_pm:
            out['opp'] = b
    return out


def find_cached(rd, self_pm, opp_pm, arena=None, pid=None, verbose=False, maxhp=None,
                cop=None, no_scan=False):
    """先走偏移缓存（≈0.3 ms），失败再 nrthunt 扫（3.3 s），成功后写回缓存。

    no_scan=True：只试偏移缓存，绝不触发 find_fp1/find 全量扫描（零扫描采集用）。
    """
    if arena:
        r = find_fast(rd, arena, self_pm, opp_pm, pid=pid, maxhp=maxhp)
        if r.get('n') == 2:
            if verbose:
                print('[hp_true] off-cache 命中 self=%#x opp=%#x' % (r['self'], r['opp']))
            return r
    if no_scan:
        return {'self': 0, 'opp': 0, 'n': 0, 'how': 'nosean-off-cache-miss'}
    _f1 = find_fp1(rd, self_pm, opp_pm, verbose=verbose, cop=cop)
    if _f1.get('n') == 2:
        if arena and pid:
            _off_save(pid, arena, _f1)
        return _f1
    r = find(rd, self_pm, opp_pm, verbose=verbose, maxhp=maxhp)
    if r.get('n') == 2 and arena and pid:
        _off_save(pid, arena, r)
        r['how'] = 'scan'
    return r


def read(rd, tbl):
    """读一方 {hp, maxhp, ratio}；tbl=0 时返回 None 值。"""
    if not tbl:
        return {'hp': None, 'maxhp': None, 'ratio': None}
    cur, mx = rd.read_i32([tbl + F_CUR, tbl + F_MAX])
    r = None
    if mx and mx > 0:
        r = float(cur) / float(mx)
        if r < 0.0:
            r = 0.0
        if r > 1.0:
            r = 1.0
    return {'hp': cur, 'maxhp': mx, 'ratio': r}


if __name__ == '__main__':
    import cd_live as CD
    import relaunch as R
    import live_fast as LF
    pid = int(R.pid())
    c = CD.CD(pid=pid)
    c.locate(verbose=False)
    f = LF.Fast(verbose=False)
    f.build()
    fr = f.frame()
    T = find(c.rd, fr['self']['pm'], fr['opp']['pm'], verbose=True)
    print('[hp_true] map', {k: (hex(v) if v else 0) for k, v in T.items()})
    print('  self', read(c.rd, T['self']))
    print('  opp ', read(c.rd, T['opp']))
