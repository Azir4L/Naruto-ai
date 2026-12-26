# -*- coding: utf-8 -*-
"""本人(uid) vs 他人：按忍者切分动作指纹，含 combo/hold 占比。"""
import os, sys, json, pickle, argparse, collections
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))
from runtime import nrt_actions as NA
NAMES = {i: n for i, n in enumerate(NA.ACTION_NAMES)}
PKL = os.path.join(ROOT, '.tmp', '_seqs.pkl')
NIN = os.path.join(ROOT, 'models', 'rec_ninja.json')
NAM = os.path.join(ROOT, 'models', 'ninja_names.json')
OUT = os.path.join(ROOT, 'models', 'owner_profile.json')

MOVE = set(range(0, 9))
SKILL = {NA.ATTACK, NA.SKILL1, NA.SKILL2, NA.SKILL3, NA.SUB, NA.EXTRA, NA.SUMMON, NA.SCROLL}
COMBO = set(range(NA.FIRST_COMBO, NA.FIRST_COMBO + 5))
HOLD = set(range(NA.FIRST_HOLD, NA.FIRST_HOLD + 5))

def prof(seqs):
    m = collections.Counter()
    nf = 0
    for s in seqs:
        nf += len(s)
        u, c = np.unique(s, return_counts=True)
        for k, v in zip(u.tolist(), c.tolist()):
            m[k] += v
    tot = float(nf) or 1.0
    def frac(S):
        return round(sum(v for k, v in m.items() if k in S) / tot, 4)
    return {
        'frames': int(nf),
        'move': frac(MOVE),
        'still': frac({NA.STILL}),
        'skill_raw': frac(SKILL),
        'combo': frac(COMBO),
        'hold': frac(HOLD),
        'top': {NAMES.get(k, str(k)): round(v / tot, 4) for k, v in m.most_common(10)},
        'combo_detail': {NAMES.get(k, str(k)): round(v / tot, 5) for k, v in m.items() if k in COMBO},
        'hold_detail': {NAMES.get(k, str(k)): round(v / tot, 5) for k, v in m.items() if k in HOLD},
    }

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--top', type=int, default=8)
    a = ap.parse_args()
    seqs, metas = pickle.load(open(PKL, 'rb'))
    ninja = json.load(open(NIN, encoding='utf-8'))
    nm = json.load(open(NAM, encoding='utf-8'))
    mine = collections.defaultdict(list)
    other = collections.defaultdict(list)
    allmine = []; allother = []
    for seq, mt in zip(seqs, metas):
        v = ninja.get(mt[0]) or {}
        me = v.get('me') or [0]
        nid = str(me[0])
        if nid == '0':
            continue
        arr = np.asarray(seq, dtype=np.int16)
        uid = v.get('my_uid')
        # 每份录像的 me[0] 都是「录像所有者」的主忍者，故全部属于本人视角
        mine[nid].append(arr)
        allmine.append(arr)
    res = {
        'owner_uid': int(os.environ.get('NRT_OWNER_UID', '0')),
        'all': prof(allmine),
        'by_ninja': {k: dict(prof(v), **{'name': nm.get(k, '?'), 'rounds': len(v)})
                     for k, v in mine.items() if len(v) >= 12},
    }
    json.dump(res, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    p = res['all']
    print('== 全体 %d 帧 ==' % p['frames'])
    print('   move %.2f%%  still %.2f%%  skill %.2f%%  combo %.2f%%  hold %.2f%%' % (
        p['move']*100, p['still']*100, p['skill_raw']*100, p['combo']*100, p['hold']*100))
    print('   combo_detail', p['combo_detail'])
    print('   hold_detail', p['hold_detail'])
    for k, v in sorted(res['by_ninja'].items(), key=lambda kv: -kv[1]['rounds'])[:a.top]:
        print('   %-6s %-26s r=%-4d skill %.2f%% combo %.2f%% hold %.2f%%' % (
            k, v['name'][:26], v['rounds'], v['skill_raw']*100, v['combo']*100, v['hold']*100))

if __name__ == '__main__':
    main()