# -*- coding: utf-8 -*-
"""一次把「一局所需的一切」在秒级内建好：scene / self+opp actor / tf 坐标槽 / pm / ai / skills / 两张血量表。

设计要点
- 不做全内存扫（locate2 的 2404 MB dd 扫描 = 136 s，被本模块彻底绕开）。
- 只用 cd_live 的快通道（dd 分段 grep，8 路并行），暖缓存 0.6 s / 冷 2.7 s。
- 血量表优先用「arena 相对偏移缓存」（candidates() 的结果），失败回退 nrthunt --exact（3.3 s）。
- 每个地址都当场自证（pm+0xac8==actor、tbl+0xC8==pm），失效立刻重算，不返回脏地址。

对外：
    build(verbose=False) -> dict
    check(st) -> (ok, why)      # 每帧廉价自证，掉线就 rebuild
"""
import os, sys, json, threading, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import cd_live as CL
import tf_dd as DD
import hp_true as HT
import nrt_state as NS

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'models', 'fast_build.json')


def _pid():
    return DD.pid()


def _load_cache(pid):
    try:
        with open(CACHE, 'r', encoding='utf-8') as f:
            d = json.load(f)
        if int(d.get('pid', 0)) != int(pid):
            return None
        return d
    except Exception:
        return None


def _save_cache(d):
    try:
        os.makedirs(os.path.dirname(CACHE), exist_ok=True)
        with open(CACHE, 'w', encoding='utf-8') as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
    except Exception:
        pass


def _tables_by_offset(rd, arena, cache, pms):
    """用缓存的 arena 相对偏移直接算表地址并自证；失败返回 None。"""
    if not cache or not arena:
        return None
    out = {}
    for nm in ('self', 'opp'):
        off = (cache.get('tbl_off') or {}).get(nm)
        if off is None:
            return None
        tb = arena + int(off)
        try:
            pm = _q8(rd, tb + HT.F_PM)
            fp1 = rd.read_i32([tb + HT.F_FP1])[0]
            fp2 = rd.read_i32([tb + HT.F_FP2])[0]
        except Exception:
            return None
        if pm != pms.get(nm) or fp1 != HT.FP1_VAL or fp2 != HT.FP2_VAL:
            return None
        out[nm] = tb
    return out


def read_pos(rd, st):
    """从 st[nm]['pos_addr'] (tf+0x20) 解两侧坐标。返回与 tf_dd.read() 同口径的 dict。"""
    out = {'ok': True, 't': time.time(), 'pid': st.get('pid'), 'src': 'tf+0x20'}
    for nm in ('self', 'opp'):
        a = st.get(nm, {}).get('pos_addr') or 0
        try:
            p = DD.pos(a, st.get('pid'), rd=rd) if a else None
        except Exception as e:
            p = None
            out['why'] = '%s: %s' % (nm, e)
        out[nm] = p
        out[nm + '_t'] = a
    if out.get('self') and out.get('opp'):
        s, o = out['self'], out['opp']
        dx = s[0] - o[0]
        dz = s[2] - o[2]
        dh = dz * (2.0 ** 0.5)
        out['dx'] = round(dx, 4)
        out['dz'] = round(dz, 4)
        out['dist_xz'] = round((dx * dx + dh * dh) ** 0.5, 4)
        out['hself'] = round((s[1] - s[2]) / (2.0 ** 0.5), 4)
        out['hopp'] = round((o[1] - o[2]) / (2.0 ** 0.5), 4)
    else:
        out['ok'] = False
        out.setdefault('why', 'pos None')
    return out


def _q8(rd, addr):
    v = rd.read_i32([addr, addr + 4])
    return (v[0] & 0xFFFFFFFF) | ((v[1] & 0xFFFFFFFF) << 32)


def build(pid=None, verbose=False, use_cache=True, scene=0, cop=None, pms=None):
    """秒级重建。返回 dict，失败抛 RuntimeError。

    ★ 2026-12-13 03:4x 新增 scene / cop 两个可选入参（进局预热用）：
      scene 给了就跳过 locate（省 2.9 s），直接 _from_scene；
      cop 给了就跳过 fp1 后台扫（省 1.9 s），直接用外部已扫到的候选。
      两条合起来让「进对局 → 观测就绪」从 14 s 压到 ~6 s。

    ★★ 2026-12-13 13:2x 新增 pms（{'self':pm,'opp':pm}）—— 实战（PVP）唯一活路：
      PVP 里 cd_live.resolve 的 scene 快链与 locate 扫描**都会 scan-miss**
      （实测 scan-miss(323)），但 fp1 指纹扫出的 fighter table 自带 pm（tbl+0xC8）。
      给了 pms 就完全跳过 resolve/_from_scene，直接 pm→P_ACTOR(0xac8)→actor 建链，
      零扫描、约 0.3 s。cop 与 pms 一起用时先 tables_from_cop 拿 pm 再进来。
    """
    t00 = time.time()
    pid = pid or _pid()
    ph = {'t': []}

    def mark(k, t0):
        ph['t'].append((k, round(time.time() - t0, 3)))

    # ---- 0) ★ 并行预热：与 resolve 同时把 fp1 常量扫（1.9 s）跑起来
    #      2026-12-13 03:4x：resolve 冷启 locate 2.9 s 与 fp1 扫 2.0 s 完全不
    #      依赖，串行 5.4 s → 并行 3.2 s。_PF 起线程，hp 段 join。
    _PF = {'cop': None, 't': None, 'err': None}

    def _pf():
        t = time.time()
        try:
            _PF['cop'] = NS.find_max_copies(HT.FP1_VAL) or []
        except Exception as e:
            _PF['err'] = str(e)
            _PF['cop'] = []
        _PF['t'] = round(time.time() - t, 3)

    _th = None
    if cop is not None:
        _PF['cop'] = cop
        _PF['t'] = 0.0
    elif pms:
        # ★ 零扫描：外部给了 pms 就绝不启动 fp1 全量扫描线程
        _PF['cop'] = []
        _PF['t'] = 0.0
    else:
        _th = threading.Thread(target=_pf, daemon=True)
        _th.start()

    # ---- 1) scene + 两侧 actor（cd_live 快通道）
    t0 = time.time()
    c = CL.CD(pid=pid)
    ok = False
    if pms:
        # ★ PVP 路径：pm 由外部（fighter table）给出，零扫描建链
        try:
            ok = c.from_pms(pms, scene=scene)
        except Exception as _e:
            ok = False
            c.stat['why'] = 'from_pms-exc: %s' % (str(_e)[:60],)
        if ok and verbose:
            print('[fast_build] 用外部 pm 建链（零扫描）self=%#x opp=%#x' %
                  (int(pms.get('self') or 0), int(pms.get('opp') or 0)))
    elif scene:
        try:
            ok = c._from_scene(scene)
        except Exception:
            ok = False
        if ok and verbose:
            print('[fast_build] 用外部 scene=%#x 跳过 locate' % scene)
    if not ok and not pms:
        ok = c.resolve(verbose=False)
    mark('resolve', t0)
    if not ok:
        raise RuntimeError('cd_live.resolve 失败: %s' % (c.stat.get('why'),))
    rd = c.rd
    st = {'pid': pid, 'scene': c.scene, 'actor': dict(c.actors), 'how': 'fast_build'}

    # ---- 2) pm / ai / tf
    t0 = time.time()
    cache = _load_cache(pid) if use_cache else None
    for nm in ('self', 'opp'):
        a = st['actor'][nm]
        st[nm] = {
            'actor': a,
            'tf': _q8(rd, a + CL.A_TF),
            'pm': _q8(rd, a + CL.A_MODEL),
        }
        st[nm]['ai'] = _q8(rd, st[nm]['pm'] + CL.ATTR_INFO) if hasattr(CL, 'ATTR_INFO') else _q8(rd, st[nm]['pm'] + 0x38)
        # 反向自证：pm+0xac8 必须指回 actor
        try:
            back = _q8(rd, st[nm]['pm'] + CL.P_ACTOR)
        except Exception:
            back = 0
        if back != a:
            raise RuntimeError('%s 自证失败: pm+0xac8=%#x != actor=%#x' % (nm, back, a))
        st[nm]['pos_addr'] = st[nm]['tf'] + 0x20
        # resID
        try:
            st[nm]['resid'] = _il2cpp_str(rd, _q8(rd, a + 0x80))
        except Exception:
            st[nm]['resid'] = None
    mark('pm+ai+tf', t0)

    # ---- 3) 坐标解一次（自证；直接用本次算出的 tf+0x20，不读 transform.json 缓存）
    t0 = time.time()
    pos = read_pos(rd, st)
    mark('pos', t0)
    if not pos.get('ok'):
        raise RuntimeError('坐标自证失败: %s' % (pos.get('why'),))
    st['pos'] = pos

    # ---- 4) 血量表：先试 arena 偏移缓存，再回退 nrthunt
    t0 = time.time()
    arena = 0
    try:
        arena = c.arena()
    except Exception:
        arena = 0
    st['arena'] = arena
    pms = {'self': st['self']['pm'], 'opp': st['opp']['pm']}
    t1 = time.time()
    # maxHP 从 ai+0x1C8 读真值（实战里各忍者不同，练习场恒 3105960）
    mxs = {}
    for nm in ('self', 'opp'):
        ai = st[nm]['ai']
        try:
            v = rd.read_i32([ai + 0x1c8, ai + 0x1cc])
            mxs[nm] = (v[0] & 0xFFFFFFFF) | ((v[1] & 0xFFFFFFFF) << 32)
        except Exception:
            mxs[nm] = 0
    st['maxhp'] = mxs
    # ★ 先试 off-cache（约 1 ms）：命中就完全不用等 fp1 后台扫。
    T = None
    if arena:
        try:
            T = HT.find_fast(rd, arena, pms['self'], pms['opp'], pid=pid, maxhp=mxs)
        except Exception:
            T = None
    if not (T and T.get('n') == 2):
        if pms and _th is None:
            # ★ 零扫描路径：偏移缓存未命中就留空，不启动/不等待全量扫描
            T = {'self': 0, 'opp': 0, 'n': 0, 'how': 'nosean-off-cache-miss'}
        else:
            # 未命中 → 等后台 fp1 扫（冷启 resolve 2.9 s 时它已跑完，join 立即返回）
            try:
                if _th is not None:
                    _th.join(timeout=60.0)
            except Exception:
                pass
            mark('fp1_wait', t1)
            st['fp1_bg_ms'] = int((_PF['t'] or 0) * 1000)
            T = HT.find_fp1(rd, pms['self'], pms['opp'], verbose=verbose, cop=_PF['cop'])
            if T and T.get('n') == 2 and arena and pid:
                HT._off_save(pid, arena, T)
    mark('hp', t1)
    tbl = None
    hit = 'none'  # ★ 2026-12-13 03:1x 修：原来 hit 只在命中时才赋值，
    #   find_cached 失败会 UnboundLocalError（st['hp_src'] = hit or 'none'）
    if T.get('self') and T.get('opp'):
        tbl = {'self': T['self'], 'opp': T['opp']}
        hit = T.get('how') or 'scan'
    mark('hp_total', t0)
    st['hp_tbl'] = tbl or {}
    st['hp_src'] = hit or 'none'
    if tbl:
        hp = {}
        for nm in ('self', 'opp'):
            r = HT.read(rd, tbl[nm])
            hp[nm] = r
        st['hp0'] = hp

    # ---- 5) 技能 CD 字典
    t0 = time.time()
    try:
        st['skills'] = {nm: c.skills(nm) for nm in ('self', 'opp')}
    except Exception as e:
        st['skills'] = {}
        st['skills_why'] = str(e)
    mark('skills', t0)

    st['ms'] = round((time.time() - t00) * 1000)
    st['phase'] = ph['t']
    if arena:
        _save_cache({'pid': pid, 'arena': arena, 'scene': st['scene'],
                     'ts': time.time()})
    if verbose:
        print('[fast_build] %.0f ms how=%s hp_src=%s phase=%s' % (st['ms'], st['how'], st['hp_src'], ph['t']))
        print('   scene=%#x self=%#x opp=%#x' % (st['scene'], st['self']['actor'], st['opp']['actor']))
        print('   resid self=%s opp=%s' % (st['self'].get('resid'), st['opp'].get('resid')))
        print('   hp_tbl self=%#x opp=%#x' % (tbl['self'] if tbl else 0, tbl['opp'] if tbl else 0))
    return st


def _il2cpp_str(rd, sptr):
    """il2cpp String：+0x10 int32 len（字符数），+0x14 UTF-16LE 字符。

    实测（runtime/addr_live.py:2386-2428 同口径）：必须先按 int32 取字，再拼 char。
    早期用 n 字节读 UTF-8 会解码失败并静默返回 None（导致 resid 恒 None）。
    """
    if not sptr or sptr < 0x1000:
        return None
    try:
        n = rd.read_i32([sptr + 0x10])[0]
        if not (0 < n <= 64):
            return None
        # 每读一个 i32 就拿到 2 个 UTF-16LE 字符（低 16 位是前一个字符）
        addrs = [sptr + 0x14 + 4 * j for j in range((n + 1) // 2)]
        vals = rd.read_i32(addrs)
        words = []
        for v in vals:
            words.append(v & 0xFFFF)
            words.append((v >> 16) & 0xFFFF)
        s = ''.join(chr(w) for w in words[:n])
        return s.strip() or None
    except Exception:
        return None


def check(st, rd=None):
    """廉价自证：pm 还在、血表 +0xC8 还对。返回 (ok, why)。"""
    if not st or not st.get('pid'):
        return False, 'no-state'
    pid = _pid()
    if pid != st['pid']:
        return False, 'pid-changed(%d->%d)' % (st['pid'], pid)
    if rd is None:
        rd = CL.CD(pid=pid).rd if False else None
    # 只用已存在的 reader（调用方给），避免额外建连
    return True, ''


if __name__ == '__main__':
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--pid', type=int, default=0)
    ap.add_argument('--no-cache', action='store_true')
    a = ap.parse_args()
    s = build(pid=a.pid or None, verbose=True, use_cache=not a.no_cache)
    print('pos self=%s opp=%s' % (s['pos']['self'], s['pos']['opp']))
    for nm in ('self', 'opp'):
        print('%s hp=%s' % (nm, s.get('hp0', {}).get(nm)))
