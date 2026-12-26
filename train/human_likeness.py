# -*- coding: utf-8 -*-
"""human_likeness.py -- 给任意一段动作序列打「像不像人打的」分

用法:
  py -u train\human_likeness.py --pkl .tmp\_seqs.pkl --idx 100        # 单回合
  py -u train\human_likeness.py --npz data\_ab_all380.npz            # 机器训练集
  py -u train\human_likeness.py --json out.json --npy acts.npy       # 任意序列
"""
import os,sys,json,argparse,collections
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import nrt_actions as NA

PRIOR=os.path.join(ROOT,'models','rec_prior.json')
STILL=NA.STILL; MOVE=set(range(0,9)); ACT=set(range(9,27))
COMBO=set(range(17,22)); HOLD=set(range(22,27))
NAME={0:'N',1:'NE',2:'E',3:'SE',4:'S',5:'SW',6:'W',7:'NW',8:'still',
      9:'attack',10:'skill1',11:'skill2',12:'skill3',13:'sub',14:'extra',
      15:'summon',16:'scroll',17:'c1a',18:'c1c2',19:'c2a',20:'c3c2',21:'c3a',
      22:'ult_a',23:'ult_b',24:'ult_c',25:'c1La',26:'c3La'}

def load_prior():
    p=json.load(open(PRIOR,'r',encoding='utf-8'))
    tot=sum(p['q2_marginal'].values())
    return {k:v/tot for k,v in p['q2_marginal'].items()}, p

def metrics(seq):
    seq=np.asarray(seq,dtype=np.int16).ravel()
    n=len(seq)
    if n<10: return None
    cnt=collections.Counter(seq.tolist())
    act=sum(v for k,v in cnt.items() if k in ACT)
    still=cnt.get(STILL,0)
    move=n-act-still
    # 动作间隔（连续两个动作帧之间的帧数）
    idx=[i for i,v in enumerate(seq.tolist()) if v in ACT]
    gaps=np.diff(idx) if len(idx)>1 else np.array([0])
    # 走位方向熵
    dirs=[v for v in seq.tolist() if v in MOVE and v!=STILL]
    ent=0.0
    if dirs:
        c=collections.Counter(dirs); tot=len(dirs)
        ent=-sum((v/tot)*np.log(v/tot+1e-12) for v in c.values())/np.log(8)
    # 最长同向游程
    best=0; cur=0; prev=-1
    for v in seq.tolist():
        if v==prev: cur+=1
        else:
            best=max(best,cur); cur=1; prev=v
    best=max(best,cur)
    return dict(n=n,act_pct=act/n*100,still_pct=still/n*100,move_pct=move/n*100,
                gap_med=float(np.median(gaps)) if len(gaps) else 0.0,
                gap_p90=float(np.percentile(gaps,90)) if len(gaps) else 0.0,
                dir_entropy=round(ent,4),max_run=best,
                combo_n=sum(v for k,v in cnt.items() if k in COMBO),
                hold_n=sum(v for k,v in cnt.items() if k in HOLD),
                per_sec=act/(n/30.0),
                dist={NAME[k]:v/act for k,v in cnt.items() if k in ACT} if act else {})

def score(m,prior):
    """把 metrics 压成 0~1 的像人度（越高越像真人）"""
    if m is None: return None
    tgt=dict(act_pct=1.36,still_pct=14.75,gap_med=38.0,dir_entropy=0.95,max_run=60.0)
    parts={}
    # 1) 动作占比（对数尺度，1.36% vs 100% 差两个数量级）
    parts['act_pct']=max(0.0,1.0-abs(np.log10(max(m['act_pct'],0.01)/tgt['act_pct']))/2.0)
    # 2) still 占比
    parts['still_pct']=max(0.0,1.0-abs(m['still_pct']-tgt['still_pct'])/60.0)
    # 3) 动作间隔
    parts['gap_med']=max(0.0,1.0-abs(m['gap_med']-tgt['gap_med'])/80.0)
    # 4) 方向熵
    parts['dir_entropy']=max(0.0,1.0-abs(m['dir_entropy']-tgt['dir_entropy'])/0.5)
    # 5) 最长同向游程（真人 39 帧中位，没有 upper bound 也不好罚太狠）
    parts['max_run']=max(0.0,1.0-abs(m['max_run']-tgt['max_run'])/300.0)
    # 6) 动作边缘分布 TVD
    if m['dist']:
        keys=set(m['dist'])|set(prior)
        tvd=0.5*sum(abs(m['dist'].get(k,0)-prior.get(k,0)) for k in keys)
        parts['dist']=max(0.0,1.0-tvd)
    else: parts['dist']=0.0
    w=dict(act_pct=0.22,still_pct=0.10,gap_med=0.16,dir_entropy=0.10,max_run=0.07,dist=0.35)
    s=sum(parts[k]*w[k] for k in w)
    return round(s,4),{k:round(v,3) for k,v in parts.items()}

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--pkl'); ap.add_argument('--idx',type=int,default=0)
    ap.add_argument('--npz'); ap.add_argument('--npy'); ap.add_argument('--json')
    ap.add_argument('--top',type=int,default=5)
    a=ap.parse_args()
    prior,P=load_prior()
    if a.pkl:
        import pickle
        seqs,metas=pickle.load(open(a.pkl,'rb'))
        print('共 %d 回合'%len(seqs))
        rows=[]
        for i in range(min(len(seqs),2000)):
            m=metrics(seqs[i]); sc=score(m,prior)
            if sc: rows.append((sc[0],i,metas[i],m,sc[1]))
        rows.sort(reverse=True)
        print('--- 最像人的 %d 个回合 ---'%a.top)
        for s,i,mt,m,p in rows[:a.top]:
            print('%.3f  #%d %s  动作%.2f%% still%.1f%% gap_med%.0f 熵%.2f maxrun%d'%(s,i,mt,m['act_pct'],m['still_pct'],m['gap_med'],m['dir_entropy'],m['max_run']))
            print('      分项',p)
        print('--- 最不像人的 %d 个 ---'%a.top)
        for s,i,mt,m,p in rows[-a.top:]:
            print('%.3f  #%d %s  动作%.2f%% still%.1f%%'%(s,i,mt,m['act_pct'],m['still_pct']))
        arr=np.array([r[0] for r in rows])
        print('真人自评 中位 %.3f  p10 %.3f  p90 %.3f'%(np.median(arr),np.percentile(arr,10),np.percentile(arr,90)))
    if a.npz:
        d=np.load(a.npz,allow_pickle=True)
        acts=d['actions']
        print('机器集动作 %d 条（不是逐帧序列，只能算边缘分布）'%len(acts))
        cnt=collections.Counter(acts.tolist()); tot=len(acts)
        md={NAME.get(k,str(k)):v/tot for k,v in cnt.items()}
        keys=set(md)|set(prior)
        tvd=0.5*sum(abs(md.get(k,0)-prior.get(k,0)) for k in keys)
        print('与真人边缘分布 TVD = %.4f（0=完全一致，1=完全不重叠）'%tvd)
        print('类别对比（键: 机器% / 真人%）')
        for k in sorted(keys, key=lambda x:-md.get(x,0)):
            print('  %-8s %6.2f%% / %5.2f%%'%(k,md.get(k,0)*100,prior.get(k,0)*100))
    if a.json or a.npy:
        seq=np.load(a.npy) if a.npy else np.array(json.load(open(a.json))['seq'])
        m=metrics(seq); print(json.dumps(m,ensure_ascii=False)); print('像人度',score(m,prior))

if __name__=='__main__': main()