# -*- coding: utf-8 -*-
'''calib_align.py -- 按键日志 x 录像 对齐 + 共现统计

把 calib_key.py 采到的物理按键时刻，和 LocalRecord 录像里的输入记录对齐，
输出「哪个键 -> 哪个 (X,Y,Z,W) 码」的共现表。

用法:
  py -u scripts/calib_align.py --keys .tmp/keys_20261211_170000.csv --rec C:/Temp/recs/_rec/2026_12_11T17_05_00
  py -u scripts/calib_align.py --keys ... --rec ... --top 12
'''
import os, sys, struct, json, time, argparse

FPS = 30.0
TOL = 0.12          # 共现判定的时间容差（秒）= 3.6 帧


def varint(b, i):
    r = 0; s = 0; n = len(b)
    while i < n:
        c = b[i]; i += 1
        r |= (c & 0x7f) << s
        if not (c & 0x80): break
        s += 7
        if s > 63: break
    return r, i


def pbs(b):
    out = []; i = 0; n = len(b)
    while i < n:
        try:
            k, i = varint(b, i)
        except Exception:
            break
        t = k >> 3; w = k & 7
        if t == 0: break
        if w == 0:
            v, i = varint(b, i)
        elif w == 1:
            v = b[i:i+8]; i += 8
        elif w == 2:
            L, i = varint(b, i)
            v = b[i:i+L]; i += L
        elif w == 5:
            v = b[i:i+4]; i += 4
        else:
            break
        out.append((t, w, v))
    return out


def one(fs, tag, w=None):
    for t, ww, v in fs:
        if t == tag and (w is None or ww == w): return v
    return None


def floats(v):
    if not isinstance(v, (bytes, bytearray)): return []
    n = len(v) // 4
    if n <= 0: return []
    return list(struct.unpack('<%df' % n, v[:4*n]))


def records(pay):
    '''流式切出 13 字节主记录 -> (rawframe, P, X, Y, Z, W)。短记录直接跳过。'''
    out = []; i = 0; n = len(pay)
    while i + 12 < n:
        if pay[i+1] == 1 and pay[i+2] in (1, 2) and pay[i+3] == 1 and pay[i+4] == 0xF3 and pay[i+5] == 3:
            out.append((pay[i], pay[i+2], pay[i+6], pay[i+7], pay[i+11], pay[i+12]))
            i += 13
        else:
            i += 1
    return out


def unwrap(recs):
    out = []; prev = None
    for (f, p, x, y, z, w) in recs:
        if prev is None:
            prev = f
        else:
            d = (f - (prev % 256)) % 256
            if d > 128: d -= 256
            prev = prev + d
        out.append((prev, p, x, y, z, w))
    return out


def load_rounds(path):
    b = open(path, 'rb').read()
    top = pbs(b)
    f3 = one(top, 3, 2)
    if not f3: return []
    rounds = []
    for t, w, v in pbs(f3):
        if t != 1: continue
        rf = pbs(v)
        pay = one(rf, 1, 2)
        frames = one(rf, 2, 0) or 0
        ts = []
        for t2, w2, v2 in rf:
            if t2 == 6:
                if w2 == 5: ts.append(struct.unpack('<f', v2)[0])
                elif w2 == 2: ts.extend(floats(v2))
        recs = unwrap(records(pay)) if pay else []
        rounds.append({'frames': frames, 'ts0': (ts[0] if ts else 0.0), 'ts_n': len(ts), 'recs': recs})
    return rounds


def load_keys(path):
    '''返回 (t, key, down, x, y)。x/y 只在鼠标事件上有值，其余为 None。'''
    ev = []
    for ln in open(path, encoding='utf-8'):
        ln = ln.rstrip(chr(10)).rstrip(chr(13))
        if not ln or ln.startswith('#'): continue
        p = ln.split(chr(9))
        if len(p) < 3: continue
        x = y = None
        if len(p) >= 5:
            try:
                xi, yi = int(p[3]), int(p[4])
                if xi or yi:
                    x, y = xi, yi
            except Exception:
                pass
        try:
            ev.append((float(p[0]), p[1], int(p[2]), x, y))
        except Exception:
            pass
    return ev


def build(rounds):
    ev = []
    for ri, r in enumerate(rounds):
        for rec in r['recs']:
            ev.append((r['ts0'] + rec[0] / FPS, ri, rec))
    ev.sort()
    return ev


def align(ev, keys, xset=None):
    '''穷举帧级偏移，找让「按键时刻」最贴近「记录时刻」的那个偏移。
    xset: 只拿这些 X 类型的记录参与对齐（None=全部）。事件型 X 稀疏且与按键同源，对齐对比度更高。'''
    if not ev: return None
    if xset is not None:
        ev2 = [e for e in ev if e[2][2] in xset]
        if len(ev2) >= 20:
            ev = ev2
    tev0 = ev[0][0]
    H = {}
    for (t, ri, rec) in ev:
        k = int(round((t - tev0) * FPS))
        H[k] = H.get(k, 0) + 1
    down = [e[0] for e in keys if e[2] == 1]
    if not down: return None
    tk0 = down[0]
    K = [int(round((t - tk0) * FPS)) for t in down]
    hmax = max(H.keys()); kmax = max(K)
    best = None; scores = []
    for s in range(-hmax, kmax + 1):
        sc = 0
        for k in K:
            sc += H.get(k - s, 0)
        scores.append((sc, s))
    scores.sort(reverse=True)
    best = scores[0]
    return {'shift': best[1], 'score': best[0], 'n_key': len(K), 'n_ev': len(ev),
            'runner': scores[1] if len(scores) > 1 else None,
            'empty_frac': sum(1 for s in scores if s[0] == 0) / max(1, len(scores))}


def cooccur(ev, keys, res):
    '''按对齐结果统计每个键按下后 TOL 内的记录码。'''
    s = res['shift']
    down = [(e[0], e[1]) for e in keys if e[2] == 1]
    tk0 = down[0][0]
    tev0 = ev[0][0]
    # 记录时刻 -> 它的 keyframe（转成与 tk0 同一帧坐标系下的帧号）
    evf = [(int(round((t - tev0) * FPS)), rec, ri) for (t, ri, rec) in ev]
    tol = int(round(TOL * FPS))
    evf.sort()
    import bisect
    pos = [p[0] for p in evf]
    tab = {}
    for (t, k) in down:
        fk = int(round((t - tk0) * FPS))
        lo = bisect.bisect_left(pos, fk - s - tol)
        hi = bisect.bisect_right(pos, fk - s + tol)
        got = [evf[i][1] for i in range(lo, hi)]
        d = tab.setdefault(k, {'n': 0, 'hit': 0, 'codes': {}})
        d['n'] += 1
        if got: d['hit'] += 1
        for (fr, p, x, y, z, w) in got:
            key2 = '%d,%d,%d,%d' % (x, y, z, w)
            c = d['codes'].setdefault(key2, 0)
            d['codes'][key2] = c + 1
    return tab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keys', required=True)
    ap.add_argument('--rec', required=True)
    ap.add_argument('--top', type=int, default=8)
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    keys = load_keys(a.keys)
    rounds = load_rounds(a.rec)
    ev = build(rounds)
    print('[keys] %d 条事件 / %d 次按下' % (len(keys), sum(1 for e in keys if e[2] == 1)))
    print('[rec]  %d 回合 / %d 条记录  frames=%s' % (len(rounds), len(ev), [r['frames'] for r in rounds]))
    if not rounds or not ev:
        print('[FAIL] 录像没有解出记录'); return 2
    down = [(t, k) for (t, k, d) in keys if d == 1]
    print('')
    print('[登记] 前 12 次按下（用来确认键位顺序）：')
    for i, (t, k) in enumerate(down[:12]):
        print('   %2d  t=%8.3f  %s' % (i + 1, t, k))
    res = align(ev, keys)
    if not res:
        print('[FAIL] 对齐全失败'); return 2
    print('')
    print('[对齐] shift=%d 帧 (%.2f s)  命中分数=%d / %d 次按下  (次优 %s)' % (
        res['shift'], res['shift'] / FPS, res['score'], res['n_key'], res['runner']))
    tab = cooccur(ev, keys, res)
    print('')
    print('[共现] 键 -> 命中率 -> top 码 (X,Y,Z,W)')
    ranks = sorted(tab.items(), key=lambda kv: -kv[1]['n'])
    for k, d in ranks:
        tops = sorted(d['codes'].items(), key=lambda kv: -kv[1])[:a.top]
        rate = 100.0 * d['hit'] / max(1, d['n'])
        print('  %-10s n=%-4d 命中 %5.1f%%  %s' % (k, d['n'], rate, tops))
    if a.json:
        out = {'keys': a.keys, 'rec': a.rec, 'align': res,
               'table': {k: {'n': v['n'], 'hit': v['hit'], 'codes': v['codes']} for k, v in tab.items()}}
        json.dump(out, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('')
        print('[out] ' + a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())