# -*- coding: utf-8 -*-
"""rec_prior.py -- 真人动作先验（只用录像的动作侧）

输入  .tmp/_seqs.pkl   runtime/rec_actionize.py 产出：1397 回合逐帧 27 维动作 ID
输出  models/rec_prior.json   可读先验表
      reports/REC_PRIOR.md    指标 + 用途

回答三件事
----------
Q1 出招密度：动作帧占比 / 间隔分布 / 走位段长度 → 决定 still 闸门与 class 权重
Q2 招式串联：一阶转移（这一招之后下一招是什么） → 决定连招特征值不值得进 obs
Q3 可预测上限：只用动作历史（零观察）预测下一招的 top-1
   → 这是 BC 的「人类参照线」。BC 若低于它，缺的是观察不是标签。

切分按文件名每 5 个留 1，与 data/val_split.json 同口径。纯计数，无 torch，1 s 跑完。
"""
import os,sys,json,pickle,collections,time
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NM=['N','NE','E','SE','S','SW','W','NW','still','attack','skill1','skill2','skill3','sub','extra','summon','scroll','c1a','c1c2','c2a','c3c2','c3a','ult_a','ult_b','ult_c','c1La','c3La']
NACT=len(NM); OFF=9; FPS=30.0
GB=[0,6,12,18,24,30,45,60,90,120,180,300,600,10**9]
def gb(g):
    for i in range(len(GB)-1):
        if GB[i]<=g<GB[i+1]: return i
    return len(GB)-2
def events_of(s):
    idx=np.where(s>=OFF)[0]; out=[]; prev=-1
    for f in idx:
        f=int(f); d=int(s[f-1]) if f>0 and s[f-1]<9 else 8
        out.append((f,int(s[f]),d,(f-prev) if prev>=0 else 10**9)); prev=f
    return out
def main():
    t0=time.time()
    seqs,metas=pickle.load(open(os.path.join(ROOT,'.tmp','_seqs.pkl'),'rb'))
    files=sorted(set(m[0] for m in metas)); val=set(files[::5])
    tot=nact=nstill=0; gaps=[]; spans=[]
    marg=collections.Counter(); tr=collections.Counter()
    trg=collections.Counter(); trd=collections.Counter()
    # 训练/验证样本：((prev,dir,gapb), next)
    tr_set=[]; va_set=[]
    for s,(fn,ri,N) in zip(seqs,metas):
        tot+=len(s); nact+=int((s>=OFF).sum()); nstill+=int((s==8).sum())
        mi=np.where(s<9)[0]
        if len(mi):
            br=np.where(np.diff(mi)>1)[0]
            st=np.r_[0,br+1]; en=np.r_[br,len(mi)-1]
            for a,b in zip(st,en):
                L=int(mi[b]-mi[a]+1)
                if L>=2: spans.append(L)
        ev=events_of(s); prev=None
        bucket=va_set if fn in val else tr_set
        for (f,a,d,g) in ev:
            marg[a]+=1
            if prev is not None:
                gaps.append(g); tr[(prev,a)]+=1; trg[(prev,gb(g),a)]+=1; trd[(prev,d,a)]+=1
                bucket.append(((prev,d,gb(g)),a))
            prev=a
    # 预测器：在不同上下文粒度下取 argmax（含回退）
    def fit_pred(keyfn):
        tbl=collections.Counter()
        for (ctx,a) in tr_set: tbl[(keyfn(ctx),a)]+=1
        best={}
        for (k,a),v in tbl.items():
            if k not in best or v>best[k][1]: best[k]=(a,v)
        return best
    def eval_pred(best,keyfn,fallback):
        ok=0; n=0
        for (ctx,a) in va_set:
            k=keyfn(ctx)
            p=best[k][0] if k in best else fallback
            ok+= (p==a); n+=1
        return ok/max(1,n), n
    maj=marg.most_common(1)[0][0]
    b1=fit_pred(lambda c:c[0])
    b2=fit_pred(lambda c:(c[0],c[2]))
    b3=fit_pred(lambda c:(c[0],c[1],c[2]))
    a1,n1=eval_pred(b1,lambda c:c[0],maj)
    a2,n2=eval_pred(b2,lambda c:(c[0],c[2]),maj)
    a3,n3=eval_pred(b3,lambda c:(c[0],c[1],c[2]),maj)
    va_marg=collections.Counter(a for (_,a) in va_set)
    maj_va=va_marg.most_common(1)[0]
    rep={}
    rep['corpus']={'files':len(files),'rounds':len(seqs),'frames':tot,'minutes':round(tot/FPS/60,1),
                   'action_frames':nact,'action_pct':round(100.0*nact/tot,2),'still_frames':nstill}
    rep['q1_density']={'action_gap_frames_med':int(np.median(gaps)),'action_gap_frames_p75':int(np.percentile(gaps,75)),
                       'action_gap_frames_p90':int(np.percentile(gaps,90)),
                       'action_per_sec_med':round(1.0/(np.median(gaps)/FPS),2),
                       'move_span_n':len(spans),'move_span_med':int(np.median(spans)),
                       'move_span_p90':int(np.percentile(spans,90)),'move_span_max':int(max(spans))}
    rep['q2_marginal']={NM[k]:v for k,v in marg.most_common()}
    tset={NM[a]:{NM[b]:v for (x,b),v in tr.items() if x==a} for a in range(NACT) if marg[a]>=200}
    rep['q2_transition']={k:dict(sorted(v.items(),key=lambda kv:-kv[1])[:5]) for k,v in tset.items()}
    rep['q3_predict']={'majority_baseline':{'cls':NM[maj_va[0]],'acc':round(maj_va[1]/max(1,n1),4),'n_val':n1},
                       'first_order':round(a1,4),'prev_plus_gap':round(a2,4),'prev_plus_dir_gap':round(a3,4),
                       'note':'只用动作历史，零观察；这是 BC 的人类参照线'}
    os.makedirs(os.path.join(ROOT,'models'),exist_ok=True)
    os.makedirs(os.path.join(ROOT,'reports'),exist_ok=True)
    json.dump(rep,open(os.path.join(ROOT,'models','rec_prior.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=1)
    print(json.dumps(rep['corpus'],ensure_ascii=False))
    print(json.dumps(rep['q1_density'],ensure_ascii=False))
    print('majority %.4f (%s)'%(maj_va[1]/n1,NM[maj_va[0]]))
    print('prev->next          %.4f'%a1)
    print('prev+gap->next      %.4f'%a2)
    print('prev+dir+gap->next  %.4f'%a3)
    print('耗时 %.1f s'%(time.time()-t0))
main()