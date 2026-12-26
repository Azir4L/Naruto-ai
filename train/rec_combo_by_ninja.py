# -*- coding: utf-8 -*-
"""按忍者统计真人连招/节奏（数据源：data/rec_actions.jsonl + models/rec_ninja.json）"""
import json, os, sys, collections, argparse

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACT = os.path.join(ROOT, 'data', 'rec_actions.jsonl')
NIN = os.path.join(ROOT, 'models', 'rec_ninja.json')
NAM = os.path.join(ROOT, 'models', 'ninja_names.json')
OUT = os.path.join(ROOT, 'models', 'rec_combo_by_ninja.json')

MAXGAP = 6

def load():
    order = []
    per = collections.defaultdict(list)
    with open(ACT, 'r', encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            k = (d['f'], d['r'])
            per[k].append((d['fr'], d['a']))
    for k in per:
        per[k].sort()
    return per

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-rounds', type=int, default=20)
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--show', default='90464')
    a = ap.parse_args()

    per = load()
    ninja = json.load(open(NIN, encoding='utf-8'))
    names = json.load(open(NAM, encoding='utf-8'))

    # ninja_id -> [(file, round)]
    by_n = collections.defaultdict(list)
    for (f, r) in per:
        v = ninja.get(f) or {}
        me = v.get('me') or [0]
        nid = str(me[0])
        if nid and nid != '0':
            by_n[nid].append((f, r))

    res = {}
    for nid, keys in by_n.items():
        if len(keys) < a.min_rounds:
            continue
        marg = collections.Counter(); pairs = collections.Counter(); lag = collections.defaultdict(list)
        holds = []; npress = 0; nround = 0
        for k in keys:
            ev = per[k]
            if not ev:
                continue
            nround += 1
            npress += len(ev)
            for fr, nm in ev:
                marg[nm] += 1
            # 同键长按
            for i in range(1, len(ev)):
                if ev[i][1] == ev[i-1][1] and 3 <= ev[i][0] - ev[i-1][0] <= 40:
                    holds.append(ev[i][0] - ev[i-1][0])
            for i in range(len(ev)):
                for j in range(i+1, min(i+8, len(ev))):
                    g = ev[j][0] - ev[i][0]
                    if g <= 0 or g > MAXGAP:
                        continue
                    p = (ev[i][1], ev[j][1])
                    pairs[p] += 1
                    lag[p].append(g)
        tot = float(sum(marg.values())) or 1.0
        combos = []
        for (x, y), n in pairs.items():
            if n < 8 or x == y:
                continue
            exp = marg[x] * marg[y] / tot
            if exp <= 0:
                continue
            lift = n / exp
            if lift < 1.3:
                continue
            lg = sorted(lag[(x, y)])
            combos.append({'a': x, 'b': y, 'n': n, 'lift': round(lift, 2),
                           'lag_med': lg[len(lg)//2]})
        combos.sort(key=lambda d: -d['lift'])
        holds.sort()
        res[nid] = {
            'name': names.get(nid, '?'),
            'rounds': nround,
            'presses': npress,
            'press_per_round': round(npress / max(1, nround), 1),
            'keys': {k: round(v / tot, 4) for k, v in marg.most_common()},
            'hold_med': holds[len(holds)//2] if holds else 0,
            'hold_n': len(holds),
            'combos': combos[:20],
        }
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('ninjas', len(res), '->', OUT)
    rank = sorted(res.items(), key=lambda kv: -kv[1]['rounds'])
    for nid, v in rank[:a.top]:
        print('  %-6s %-28s rounds=%-4d press/round=%-5.1f hold_med=%d' % (
              nid, v['name'][:26], v['rounds'], v['press_per_round'], v['hold_med']))
    v = res.get(a.show)
    if v:
        print('')
        print('== %s %s ==' % (a.show, v['name']))
        print('keys:', ', '.join('%s %.3f' % (k, x) for k, x in list(v['keys'].items())[:9]))
        for c in v['combos'][:8]:
            print('  %s -> %s  n=%-4d lift=%.2f lag_med=%dfr' % (c['a'], c['b'], c['n'], c['lift'], c['lag_med']))

if __name__ == '__main__':
    main()