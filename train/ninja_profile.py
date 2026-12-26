# -*- coding: utf-8 -*-
"""按忍者画像：27 类动作的边缘分布、同键连按、跨键连段、长按。"""
import os, sys, json, pickle, argparse, collections
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))
from runtime import nrt_actions as NA

PKL = os.path.join(ROOT, '.tmp', '_seqs.pkl')
NIN = os.path.join(ROOT, 'models', 'rec_ninja.json')
NAM = os.path.join(ROOT, 'models', 'ninja_names.json')
OUT = os.path.join(ROOT, 'models', 'ninja_profile.json')
NAMES = {i: n for i, n in enumerate(NA.ACTION_NAMES)}

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--min-rounds', type=int, default=20)
    ap.add_argument('--top', type=int, default=6)
    a = ap.parse_args()
    seqs, metas = pickle.load(open(PKL, 'rb'))
    ninja = json.load(open(NIN, encoding='utf-8'))
    nm = json.load(open(NAM, encoding='utf-8'))
    by = collections.defaultdict(list)
    for seq, mt in zip(seqs, metas):
        v = ninja.get(mt[0]) or {}
        me = v.get('me') or [0]
        nid = str(me[0])
        if nid != '0':
            by[nid].append(np.asarray(seq, dtype=np.int16))
    res = {}
    for nid, ss in by.items():
        if len(ss) < a.min_rounds:
            continue
        marg = collections.Counter(); bi = collections.Counter(); tri = collections.Counter()
        runlen = collections.Counter()
        for s in ss:
            u, c = np.unique(s, return_counts=True)
            for k, v in zip(u.tolist(), c.tolist()):
                marg[k] += v
            for i in range(len(s) - 1):
                bi[(int(s[i]), int(s[i+1]))] += 1
            for i in range(len(s) - 2):
                tri[(int(s[i]), int(s[i+1]), int(s[i+2]))] += 1
            j = 0
            while j < len(s):
                k = j
                while k + 1 < len(s) and s[k+1] == s[j]:
                    k += 1
                runlen[(int(s[j]), k - j + 1)] += 1
                j = k + 1
        tot = float(sum(marg.values())) or 1.0
        top_bi = []
        for (x, y), n in bi.most_common(600):
            if n < 15:
                continue
            ex = marg[x] * marg[y] / tot
            if ex <= 0:
                continue
            lift = n / ex
            if lift < 1.25:
                continue
            top_bi.append([NAMES.get(x, str(x)), NAMES.get(y, str(y)), n, round(lift, 2)])
            if len(top_bi) >= 14:
                break
        top_tri = []
        for (x, y, z), n in tri.most_common(300):
            if n < 12:
                continue
            top_tri.append([NAMES.get(x, str(x)), NAMES.get(y, str(y)), NAMES.get(z, str(z)), n])
            if len(top_tri) >= 10:
                break
        holds = sorted([(k, v) for k, v in runlen.items() if k[1] >= 4], key=lambda kv: -kv[1])[:8]
        res[nid] = {
            'name': nm.get(nid, '?'),
            'rounds': len(ss),
            'frames': int(sum(len(s) for s in ss)),
            'marginal': {NAMES.get(k, str(k)): round(v / tot, 4) for k, v in marg.most_common(12)},
            'actions_used': sorted({NAMES.get(k, str(k)) for k, v in marg.items() if v / tot >= 0.002}),
            'bigram': top_bi,
            'trigram': top_tri,
            'holds': [[NAMES.get(k[0], k[0]), k[1], v] for (k, v) in holds],
        }
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('ninjas', len(res), '->', OUT)
    for nid, v in sorted(res.items(), key=lambda kv: -kv[1]['rounds'])[:a.top]:
        print('')
        print('== %s %s  rounds=%d frames=%d' % (nid, v['name'], v['rounds'], v['frames']))
        print('   acts:', ', '.join('%s %.1f%%' % (k, x*100) for k, x in list(v['marginal'].items())[:7]))
        print('   bi  :', ' | '.join('%s>%s %.1fx' % (b[0], b[1], b[3]) for b in v['bigram'][:6]))
        print('   tri :', ' | '.join('%s>%s>%s x%d' % (t[0], t[1], t[2], t[3]) for t in v['trigram'][:4]))
        print('   hold:', ' | '.join('%s x%d %dfr' % (h[0], h[2], h[1]) for h in v['holds'][:4]))

if __name__ == '__main__':
    main()