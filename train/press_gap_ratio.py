# -*- coding: utf-8 -*-
"""press_gap_ratio.py — 物理按键间隔 / 配置CD 的比值分布。

目的：上一版 press_legality 把「间隔略小于 CD」也算成冷却中连点，
人类手速抖动会让合法按点刚好掉进 0.95~0.99，产生假阳性。
本脚本改看比值直方图：峰在 1.0 附近 = 玩家读 CD 后再按；峰在 0.2 附近 = 瞎点。
"""
import io, json, os, sys, collections
R = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(R)
sys.path.insert(0, os.path.join(ROOT, 'runtime'))
import cd_table as CT

ACT2SLOT = {'U_skill1':'skill1','I_skill2':'skill2','O_skill3':'skill3','K_scroll':'scroll','L_summon':'summon'}
BINS = [(0,0.1),(0.1,0.2),(0.2,0.3),(0.3,0.4),(0.4,0.5),(0.5,0.6),(0.6,0.7),(0.7,0.8),(0.8,0.9),(0.9,0.95),(0.95,1.0),(1.0,1.1),(1.1,1.3),(1.3,1.6),(1.6,2.5),(2.5,99)]

def binof(r):
    for i,(a,b) in enumerate(BINS):
        if a <= r < b:
            return i
    return len(BINS)-1

def main():
    acts = [json.loads(l) for l in io.open(os.path.join(ROOT,'data','rec_actions.jsonl'), encoding='utf-8') if l.strip()]
    nz = json.load(io.open(os.path.join(ROOT,'models','rec_ninja.json'), encoding='utf-8'))
    by = collections.defaultdict(list)
    for e in acts:
        by[(e['f'], e['r'])].append(e)
    hist = collections.defaultdict(lambda: [0]*len(BINS))
    for (fn, rd), evs in by.items():
        me = ((nz.get(fn) or {}).get('me') or [None])[0]
        if not me:
            continue
        nid = str(me)
        evs.sort(key=lambda x: x['fr'])
        prev = {}
        for e in evs:
            slot = ACT2SLOT.get(e['a'])
            if not slot:
                continue
            cd = CT.cd_frames(nid, slot)
            if not cd:
                continue
            p = prev.get(slot)
            if p is not None:
                hist[e['a']][binof((e['fr']-p)/float(cd))] += 1
            prev[slot] = e['fr']
    print('%-11s %s' % ('action','ratio bins (gap/CD)'))
    for a in ('U_skill1','I_skill2','O_skill3','K_scroll','L_summon'):
        h = hist[a]; n = sum(h)
        if not n:
            continue
        print('%-11s n=%6d  %s' % (a, n, ' '.join('%d:%d' % (i, v) for i, v in enumerate(h) if v)))
        # 关键分位
        cum = 0; q = {}
        for i, v in enumerate(h):
            cum += v
            for t in (0.25,0.5,0.75,0.9):
                if t not in q and cum >= t*n:
                    q[t] = i
        print('             p25bin=%s p50bin=%s p75bin=%s p90bin=%s' % (q.get(.25), q.get(.5), q.get(.75), q.get(.9)))
    print('bins:', ['%s-%s'%(a,b) for a,b in BINS])
    return 0

if __name__ == '__main__':
    sys.exit(main())