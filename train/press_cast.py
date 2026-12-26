# -*- coding: utf-8 -*-
"""press_cast.py — 把「物理按键流」清洗成「真实释放流」（cast）。

判据：同槽相邻按下间隔 < 配置 CD → 视为冷却中连点（不产生释放）；
     间隔 >= CD → 计一次释放。每回合第一下该槽按键视为一次释放（局初 CD 满）。

产物 models/cast_stats.json：按忍者的 cast 频次 + 全场 cast 分布，
供动作侧先验用「释放分布」而不是「按键分布」。
"""
import io, json, os, sys, collections
R = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(R)
sys.path.insert(0, os.path.join(ROOT, 'runtime'))
import cd_table as CT

ACT2SLOT = {'U_skill1':'skill1','I_skill2':'skill2','O_skill3':'skill3','K_scroll':'scroll','L_summon':'summon'}

def main():
    acts = [json.loads(l) for l in io.open(os.path.join(ROOT,'data','rec_actions.jsonl'), encoding='utf-8') if l.strip()]
    nz = json.load(io.open(os.path.join(ROOT,'models','rec_ninja.json'), encoding='utf-8'))
    by = collections.defaultdict(list)
    for e in acts:
        by[(e['f'], e['r'])].append(e)
    press = collections.Counter(); cast = collections.Counter(); rounds = 0
    secs = 0.0
    per = collections.defaultdict(lambda: {'rounds':0,'press':collections.Counter(),'cast':collections.Counter()})
    for (fn, rd), evs in by.items():
        m = nz.get(fn) or {}
        me = (m.get('me') or [None])[0]
        if not me:
            continue
        nid = str(me); rounds += 1; per[nid]['rounds'] += 1
        evs.sort(key=lambda x: x['fr'])
        last = {}
        for e in evs:
            a = e['a']
            slot = ACT2SLOT.get(a)
            if slot is None:
                if a == 'J_attack':
                    press[a] += 1; per[nid]['press'][a] += 1
                continue
            press[a] += 1; per[nid]['press'][a] += 1
            cd = CT.cd_frames(nid, slot)
            if not cd:
                continue
            p = last.get(slot)
            if p is None or (e['fr'] - p) >= cd:
                cast[a] += 1; per[nid]['cast'][a] += 1
                last[slot] = e['fr']
        if evs:
            secs += evs[-1]['fr'] / 30.0
    out = {'rounds': rounds, 'minutes': round(secs/60.0, 1), 'overall': {}, 'by_ninja': {}}
    for a in sorted(press):
        out['overall'][a] = {'press': press[a], 'cast': cast[a],
                             'cast_pct': round(100.0*cast[a]/press[a], 1) if press[a] else None,
                             'per_round': round(cast[a]/max(1,rounds), 2)}
    for nid in sorted(per, key=lambda k: -per[k]['rounds']):
        d = per[nid]
        if d['rounds'] < 20:
            continue
        out['by_ninja'][nid] = {'rounds': d['rounds'],
            'cast_per_round': {a: round(c/max(1,d['rounds']),2) for a,c in d['cast'].items()},
            'press_per_round': {a: round(c/max(1,d['rounds']),2) for a,c in d['press'].items()}}
    p = os.path.join(ROOT,'models','cast_stats.json')
    json.dump(out, io.open(p,'w',encoding='utf-8'), ensure_ascii=False, indent=1)
    print('rounds=%d  minutes=%.1f' % (rounds, secs/60.0))
    for a, v in out['overall'].items():
        print('  %-11s press=%6d cast=%6d  cast%%=%5s  次/回合=%s' % (a, v['press'], v['cast'], v['cast_pct'], v['per_round']))
    print('written', p)
    return 0

if __name__ == '__main__':
    sys.exit(main())