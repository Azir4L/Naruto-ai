# -*- coding: utf-8 -*-
"""press_legality.py — 用离线技能 CD 表检验「物理按键流」有多少是冷却中连点。

背景：DEAD_ENDS L4 发现「物理按键流 ≠ 释放流」—— 冷却中的按键照样进录像。
本脚本把 20 小时真人按键语料按忍者 CD 过一遍，量化这条结论，
并产出「合法按键流」（只在技能就绪时算一次按下），供动作侧先验清洗。

输入：data/rec_actions.jsonl（{f,r,fr,t,a}）+ models/rec_ninja.json（me[0]=忍者 id）
      + models/skillgroup_cd.json（runtime/cd_table.py）
输出：models/press_legality.json

用法：py -u train\press_legality.py
"""
import io, json, os, sys, collections

R = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(R)
sys.path.insert(0, os.path.join(ROOT, 'runtime'))
import cd_table as CT

ACT2SLOT = {
    'J_attack': None,          # 普攻无 CD
    'U_skill1': 'skill1',
    'I_skill2': 'skill2',
    'O_skill3': 'skill3',
    'K_scroll': 'scroll',
    'L_summon': 'summon',
}

def main():
    acts = [json.loads(l) for l in io.open(os.path.join(ROOT,'data','rec_actions.jsonl'), encoding='utf-8') if l.strip()]
    nz = json.load(io.open(os.path.join(ROOT,'models','rec_ninja.json'), encoding='utf-8'))
    print('events', len(acts), 'files', len(nz))
    by = collections.defaultdict(list)
    for e in acts:
        by[(e['f'], e['r'])].append(e)
    per_ninja = collections.defaultdict(lambda: {'rounds':0,'press':collections.Counter(),'illegal':collections.Counter(),'legal':collections.Counter(),'no_cd':0})
    tot = {'press':collections.Counter(),'illegal':collections.Counter(),'legal':collections.Counter(),'rounds':0,'no_cd':0}
    for (fn, rd), evs in by.items():
        m = nz.get(fn) or {}
        me = (m.get('me') or [None])[0]
        nid = str(me) if me else None
        if not nid:
            tot['no_cd'] += 1
            continue
        tot['rounds'] += 1
        per_ninja[nid]['rounds'] += 1
        evs.sort(key=lambda x: x['fr'])
        lasttrig = {}
        for e in evs:
            a = e['a']
            slot = ACT2SLOT.get(a, 'skip')
            if slot == 'skip':
                continue
            for D in (tot, per_ninja[nid]):
                D['press'][a] += 1
            if slot is None:
                continue
            cd = CT.cd_frames(nid, slot)
            if cd is None:
                continue
            prev = lasttrig.get(slot)
            if prev is not None and (e['fr'] - prev) < cd:
                for D in (tot, per_ninja[nid]):
                    D['illegal'][a] += 1
            else:
                for D in (tot, per_ninja[nid]):
                    D['legal'][a] += 1
                lasttrig[slot] = e['fr']
    out = {'rounds': tot['rounds'], 'no_ninja_rounds': tot['no_cd'], 'overall': {}, 'by_ninja': {}}
    for a in sorted(tot['press']):
        p = tot['press'][a]; il = tot['illegal'][a]; lg = tot['legal'][a]
        out['overall'][a] = {'press': p, 'legal': lg, 'illegal': il,
                             'illegal_pct': round(100.0*il/p, 1) if p else None}
    for nid in sorted(per_ninja, key=lambda k: -per_ninja[k]['rounds']):
        d = per_ninja[nid]
        if d['rounds'] < 10:
            continue
        o = {'rounds': d['rounds']}
        for a in sorted(d['press']):
            p = d['press'][a]; il = d['illegal'][a]
            if p < 50:
                continue
            o[a] = {'press': p, 'illegal_pct': round(100.0*il/p, 1)}
        out['by_ninja'][nid] = o
    p = os.path.join(ROOT,'models','press_legality.json')
    json.dump(out, io.open(p,'w',encoding='utf-8'), ensure_ascii=False, indent=1)
    print('--- overall (illegal%% = 冷却中连点) ---')
    for a, v in out['overall'].items():
        print('  %-12s press=%6d legal=%6d illegal=%6d  %s%%' % (a, v['press'], v['legal'], v['illegal'], v['illegal_pct']))
    print('--- top ninjas ---')
    for nid, v in list(out['by_ninja'].items())[:8]:
        nm = None
        try:
            nm = json.load(io.open(os.path.join(ROOT,'models','ninja_names.json'),encoding='utf-8')).get(nid)
        except Exception:
            pass
        print(' ', nid, nm, 'rounds', v['rounds'], {k: x['illegal_pct'] for k, x in v.items() if k != 'rounds'})
    print('written', p)
    return 0

if __name__ == '__main__':
    sys.exit(main())