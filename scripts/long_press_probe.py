# -*- coding: utf-8 -*-
"""长按/短按细标签探针：侧车 act 事件按最近段首(|lag|<=0.6s, 同 act)对齐到主文件段，
输出每局对齐明细与按动作的长短分布。纯离线、不依赖模拟器。"""
import os, sys, glob, json
from collections import Counter, defaultdict
_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(_ROOT, 'runtime')); sys.path.insert(0, os.path.join(_ROOT, 'scripts'))
import live_input as LI
from live_to_npz import AID_ACT, load_frames
MAX_LAG = 0.6
def actions_of_rows(rows):
    out = []
    for i, r in enumerate(rows):
        out.append((r.get('rd'), (r.get('aid') or [None])[0], r.get('t'), i))
    return out
def seg_starts(rows):
    seg = []; prev = None
    for i, r in enumerate(rows):
        aid = (r.get('aid') or [None])[0]; key = (r.get('rd'), aid)
        if key != prev:
            if aid in AID_ACT:
                seg.append({'i0': i, 't': float(r['t']), 'act': int(AID_ACT[aid]), 'aid': aid, 'rd': r.get('rd')})
            prev = key
    return seg
def seg_end(rows, i0):
    r0 = rows[i0]; j = i0
    while j + 1 < len(rows) and (rows[j+1].get('rd'), (rows[j+1].get('aid') or [None])[0]) == (r0.get('rd'), (r0.get('aid') or [None])[0]):
        j += 1
    return j
def align_events(rows, events, max_lag=MAX_LAG):
    """returns list of dict: event(t,act,dur,long,note) matched to nearest seg start of same act."""
    seg = seg_starts(rows)
    mapped = set(AID_ACT.values())
    out = []
    for e in events:
        if e.get('k') != 'act': continue
        try: a = int(e.get('act'))
        except Exception: continue
        if a not in mapped: continue
        t = float(e.get('t', 0.0))
        cand = [s for s in seg if s['act'] == a and abs(s['t'] - t) <= max_lag]
        if not cand: continue
        s = min(cand, key=lambda z: abs(z['t'] - t))
        out.append({'seg_act': a, 't': t, 'seg_t': s['t'], 'i0': s['i0'], 'lag': round(s['t'] - t, 4),
                    'dur': float(e.get('dur') or 0.0), 'long': bool(e.get('long')), 'note': str(e.get('note') or '')})
    return out
def probe(sidecar_glob):
    files = sorted(f for f in glob.glob(sidecar_glob) if not f.endswith('.input.jsonl'))
    stat = defaultdict(Counter); per_session = []
    for p in files:
        ip = p[:-6] + '.input.jsonl'
        if not os.path.exists(ip): continue
        meta, events = LI.load_input_file(ip)
        rows = load_frames(p)
        al = align_events(rows, events)
        if not al: continue
        per_session.append({'file': os.path.basename(p), 'n_aligned': len(al)})
        for z in al:
            a = z['seg_act']; c = stat[a]
            c['n'] += 1; c['long' if z['long'] else 'short'] += 1
            c['dur_sum'] += z['dur']; c['lag_sum'] += abs(z['lag'])
            j = seg_end(rows, z['i0']); c['segrows_sum'] += (j - z['i0'] + 1)
    for a in sorted(stat):
        c = stat[a]
        print('act %2d n=%4d long=%4d short=%4d mean_dur %.3f mean_segrows %.2f mean_|lag| %.3f' % (a, c['n'], c['long'], c['short'], c['dur_sum']/c['n'], c['segrows_sum']/c['n'], c['lag_sum']/c['n']))
    return stat, per_session
if __name__ == '__main__':
    probe('.cap/live/live-*.jsonl')
