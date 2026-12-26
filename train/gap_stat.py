# -*- coding: utf-8 -*-
"""实测真人技能→普攻/技能→技能的帧间隔分布，用来定连招判据（替代拍脑袋的 gap<=4）。"""
PSET = None
import os, sys, json, collections, argparse
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ACT = os.path.join(ROOT, 'data', 'rec_actions.jsonl')
OUT = os.path.join(ROOT, '.tmp', '_gapstat.json')

PAIR_WANT = [('U_skill1','J_attack'),('I_skill2','J_attack'),('O_skill3','J_attack'),
             ('U_skill1','I_skill2'),('I_skill2','O_skill3'),('O_skill3','I_skill2'),
             ('J_attack','J_attack'),('J_attack','U_skill1'),('K_scroll','J_attack'),('L_summon','J_attack')]

def main():
    per = collections.defaultdict(list)
    with open(ACT, 'r', encoding='utf-8') as f:
        for line in f:
            d = json.loads(line)
            per[(d['f'], d['r'])].append((d['fr'], d['a']))
    for k in per:
        per[k].sort()
    agg = collections.defaultdict(list)
    for k, ev in per.items():
        for i in range(len(ev)):
            for j in range(i+1, min(i+10, len(ev))):
                g = ev[j][0] - ev[i][0]
                if g <= 0 or g > 120:
                    continue
                p = (ev[i][1], ev[j][1])
                if p in PSET:
                    agg[p].append(g)
    print('%-24s %6s %5s %5s %5s %5s %5s' % ('pair','n','p10','p25','med','p75','p90'))
    out = {}
    for p in PAIR_WANT:
        v = sorted(agg.get(p, []))
        if not v:
            print('%-24s %6d  (none)' % (str(p), 0)); continue
        q = lambda f: v[min(len(v)-1, int(len(v)*f))]
        print('%-24s %6d %5d %5d %5d %5d %5d' % (p[0]+'>'+p[1], len(v), q(.10), q(.25), q(.50), q(.75), q(.90)))
        out[p[0]+'>'+p[1]] = {'n': len(v), 'p10': q(.10), 'p25': q(.25), 'med': q(.50), 'p75': q(.75), 'p90': q(.90)}
    json.dump(out, open(OUT, 'w'), indent=1)
    # 连打间隔（同键相邻）
    print('')
    same = collections.defaultdict(list)
    for k, ev in per.items():
        for i in range(1, len(ev)):
            if ev[i][1] == ev[i-1][1]:
                g = ev[i][0] - ev[i-1][0]
                if 0 < g <= 120:
                    same[ev[i][1]].append(g)
    for nm, v in sorted(same.items(), key=lambda kv: -len(kv[1]))[:8]:
        v.sort(); q = lambda f: v[min(len(v)-1, int(len(v)*f))]
        print('same %-12s n=%-6d med=%dfr p90=%dfr' % (nm, len(v), q(.5), q(.9)))

if __name__ == '__main__':
    PSET = set(PAIR_WANT)
    main()