# -*- coding: utf-8 -*-
"""把 332 场真人录像批量转成按键事件表（BC 动作标签）
输出 .tmp/rec_actions.jsonl：每行 {f: 文件, r: 轮, fr: 帧, t: 秒, a: 动作}
以及汇总 data/rec_actions_summary.json
"""
import os,sys,json,collections,time
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime')); sys.path.insert(0,os.path.join(ROOT,'scripts'))
import rec_vkey as RV
SRC=r'C:\Temp\recs\_rec'
OUT=os.path.join(ROOT,'data','rec_actions.jsonl')
os.makedirs(os.path.dirname(OUT),exist_ok=True)
PRESS={'A','D','W','W_or_S','J_attack','U_skill1','I_skill2','O_skill3','K_scroll','L_summon'}
files=[f for f in sorted(os.listdir(SRC)) if not f.startswith('LocalRecord') and f!='RecentSave' and os.path.isfile(os.path.join(SRC,f))]
t0=time.time(); nf_ok=0; nf_bad=0; n_ev=0; per=collections.Counter(); rounds_tot=0; dur_tot=0.0
with open(OUT,'w',encoding='utf-8') as fo:
    for f in files:
        try: RS=RV.rounds(os.path.join(SRC,f))
        except Exception: nf_bad+=1; continue
        if not RS: nf_bad+=1; continue
        nf_ok+=1; rounds_tot+=len(RS)
        for ri,(nf,pay) in enumerate(RS):
            dur_tot+=nf/30.0
            import bisect
            a,vk=RV.parse_round(pay)
            merged=RV.frame_index(a)
            if not merged: continue
            pos=[m[0] for m in merged]; frm=[m[1] for m in merged]
            for (pp,c,st) in vk:
                nm=RV.CODE_NAME.get(c,'')
                if nm not in PRESS: continue
                k=bisect.bisect_right(pos,pp)-1
                if k<0: continue
                fr=frm[k]
                fo.write('{"f":"%s","r":%d,"fr":%d,"t":%.3f,"a":"%s"}\n'%(f,ri,fr,fr/30.0,nm))
                n_ev+=1; per[nm]+=1
print('文件 %d 可解析 / %d 失败；回合 %d；总时长 %.0f s (%.1f min)'%(nf_ok,nf_bad,rounds_tot,dur_tot,dur_tot/60))
print('按键事件 %d 条，平均 %.1f 条/场'%(n_ev,n_ev/max(1,nf_ok)))
print('分布:',dict(per.most_common()))
print('输出:',OUT,os.path.getsize(OUT) if os.path.exists(OUT) else 0,'B')
print('耗时 %.0f s'%(time.time()-t0))
