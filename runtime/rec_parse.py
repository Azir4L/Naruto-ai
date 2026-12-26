
# -*- coding: utf-8 -*-
"""Offline LocalRecord (.pvp / LocalRecord_*) parser.

No game, no replay needed.  Produces, per round, the per-player input event
timeline:  (abs_frame, side, X, Y, Z)

Record wire format (verified 2026-12-11, app 1.80.80.79..1.80.80.8):
  13-byte main record:  [frame%256][01][P][01][F3][03][X][Y][01][40][00][Z][00]
  frame unwraps mod 256 back to the round's absolute frame index (30 fps).
  Variable-length gaps between anchors are same-frame sub-records, ignored here.
"""
import os, sys, glob, struct, json, argparse, collections

def varint(b, i):
    v = 0; sh = 0
    while True:
        if i >= len(b): raise ValueError('eof')
        c = b[i]; i += 1
        v |= (c & 0x7f) << sh; sh += 7
        if not (c & 0x80): return v, i

def pbs(b):
    """minimal protobuf walker -> [(start, end, tag, wiretype, value)]"""
    i = 0; n = len(b); out = []
    while i < n:
        s = i
        try:
            k, i = varint(b, i)
        except ValueError:
            break
        tag = k >> 3; wt = k & 7
        try:
            if wt == 0:
                v, i = varint(b, i)
            elif wt == 2:
                l, i = varint(b, i)
                if i + l > n: break
                v = b[i:i+l]; i += l
            elif wt == 5:
                v = b[i:i+4]; i += 4
            elif wt == 1:
                v = b[i:i+8]; i += 8
            else:
                break
        except ValueError:
            break
        out.append((s, i, tag, wt, v))
    return out

def _get(fields, tag, wt=2):
    for (s, e, t, w, v) in fields:
        if t == tag and w == wt: return v
    return None

def _all(fields, tag, wt=2):
    return [v for (s, e, t, w, v) in fields if t == tag and w == wt]

def sstr(v):
    try: return v.decode('utf-8')
    except Exception: return v.decode('gbk', 'replace')

def players(b):
    f2 = _get(pbs(b), 2, 2)
    if not f2: return []
    out = []
    for pv in _all(pbs(f2), 2, 2):
        f = pbs(pv)
        uid = _get(f, 1, 0)
        nick = _get(f, 2, 2)
        out.append({'uid': uid, 'nick': sstr(nick) if nick else ''})
    return out

def rounds(b):
    f3 = _get(pbs(b), 3, 2)
    if not f3: return []
    res = []
    for (s, e, t, w, v) in pbs(f3):
        if t != 1 or w != 2: continue
        cur = {'pay': None, 'frames': None, 'ts': []}
        for (s2, e2, t2, w2, v2) in pbs(v):
            if t2 == 1 and w2 == 2: cur['pay'] = v2
            elif t2 == 2 and w2 == 0: cur['frames'] = v2
            elif t2 == 6 and w2 == 5: cur['ts'].append(struct.unpack('<f', v2)[0])
            elif t2 == 6 and w2 == 2:
                for j in range(0, len(v2) - 3, 4):
                    cur['ts'].append(struct.unpack('<f', v2[j:j+4])[0])
        res.append(cur)
    return res

def raw_records(pay):
    """strict anchor scan -> [(frame_byte, P, X, Y, Z)]"""
    out = []; i = 0; n = len(pay)
    while i < n - 12:
        if pay[i+1] == 1 and pay[i+2] in (1, 2) and pay[i+3] == 1 and pay[i+4] == 0xf3 and pay[i+5] == 3:
            out.append((pay[i], pay[i+2], pay[i+6], pay[i+7], pay[i+11])); i += 13
        else:
            i += 1
    return out

def unwrap(recs):
    """frame byte -> absolute frame (delta mod 256, >128 negative)"""
    if not recs: return []
    out = []; cur = recs[0][0]
    for k, r in enumerate(recs):
        if k:
            d = (r[0] - recs[k-1][0]) % 256
            if d > 128: d -= 256
            cur += d
        out.append((cur,) + tuple(r[1:]))
    return out

def load(path):
    b = open(path, 'rb').read()
    top = pbs(b)
    ver = _get(top, 9, 2)
    uid = _get(top, 5, 0)
    rs = rounds(b)
    out = []
    for k, r in enumerate(rs):
        recs = unwrap(raw_records(r['pay'] or b''))
        out.append({'round': k, 'frames': r['frames'], 'n_rec': len(recs),
                    'ts0': (r['ts'][0] if r['ts'] else None),
                    'ts1': (r['ts'][-1] if r['ts'] else None), 'recs': recs})
    return {'path': path, 'name': os.path.basename(path),
            'ver': sstr(ver) if ver else '', 'uid': uid,
            'players': players(b), 'rounds': out}

def summarize(d):
    lines = ['FILE %s  ver=%s  uid=%s' % (d['name'], d['ver'], d['uid'])]
    for k, p in enumerate(d['players']):
        lines.append('  slot %d (P%d): uid=%s  nick=%s' % (k, k+1, p['uid'], p['nick']))
    for r in d['rounds']:
        c = collections.Counter(x[1] for x in r['recs'])
        lines.append('  round %d: frames=%s n_rec=%d P1=%d P2=%d ts=%.2f..%.2f' % (
            r['round'], r['frames'], r['n_rec'], c[1], c[2],
            r['ts0'] or -1, r['ts1'] or -1))
    return '\n'.join(lines)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', required=True)
    ap.add_argument('--summary', action='store_true')
    ap.add_argument('--rows', type=int, default=0)
    ap.add_argument('--round', type=int, default=0)
    ap.add_argument('--side', type=int, default=0)
    ap.add_argument('--win', default='')
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    d = load(a.file)
    print(summarize(d))
    if a.rows:
        r = d['rounds'][a.round]
        rr = [x for x in r['recs'] if not a.side or x[1] == a.side]
        print('idx  frame  P   X    Y    Z')
        for k, x in enumerate(rr[:a.rows]):
            print('%4d %6d  %d  %3d  %3d  %3d' % (k, x[0], x[1], x[2], x[3], x[4]))
    if a.win:
        lo, hi = [int(v) for v in a.win.split('-')]
        for side in (1, 2):
            rr = [x for x in d['rounds'][a.round]['recs'] if x[1] == side and lo <= x[0] <= hi]
            print('side P%d [%d..%d] n=%d' % (side, lo, hi, len(rr)))
            for x in rr[:60]:
                print('   f=%5d X=%3d Y=%3d Z=%3d' % (x[0], x[2], x[3], x[4]))
    if a.json:
        obj = {'name': d['name'], 'ver': d['ver'], 'uid': d['uid'], 'players': d['players'],
               'rounds': [{'round': r['round'], 'frames': r['frames'], 'recs': r['recs']} for r in d['rounds']]}
        open(a.json, 'w', encoding='utf-8').write(json.dumps(obj, ensure_ascii=False))
        print('wrote', a.json)

if __name__ == '__main__':
    main()
