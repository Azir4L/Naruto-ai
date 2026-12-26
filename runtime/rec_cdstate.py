# -*- coding: utf-8 -*-
"""从真人录像重建「每帧的技能剩余 CD」——不需要新对局就能得到的观测维度。

输入：.tmp/_seqs.pkl（rec_actionize 产物：seqs=[逐帧动作 id int16], metas=[(文件名,轮,N)]）
      models/rec_ninja.json（每文件双方忍者 id）
      models/skillgroup_cd.json（离线 CD 真值）
输出：.tmp/_cdseq.pkl（cds=[每帧 6 个技能的 remain 帧数 float16]）
"""
import os,sys,pickle,time
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import cd_table as CT
EPS=1e-3
SLOTS=[('skill1',10),('skill2',11),('skill3',12),('sub',13),('summon',15),('scroll',16)]

def build(seq, ninja):
    n=len(seq)
    cd=np.zeros((n,len(SLOTS)),dtype=np.float32)
    tot=[]
    for name,idx in SLOTS:
        f=CT.cd_frames(ninja,name)
        tot.append(float(f) if f else 0.0)
    tot=np.array(tot,dtype=np.float32)
    last=np.full(len(SLOTS),-1e9,dtype=np.float32)
    for i in range(n):
        a=int(seq[i])
        for k,(name,idx) in enumerate(SLOTS):
            if a==idx and i>0 and int(seq[i-1])!=idx:
                last[k]=i
        rem=np.maximum(0.0, tot-(i-last))
        cd[i]=np.where(tot>0, rem/np.maximum(tot,1e-6), 0.0)
    return cd, tot

def main():
    t0=time.time()
    seqs,metas=pickle.load(open(os.path.join(ROOT,'.tmp','_seqs.pkl'),'rb'))
    import json
    nj=json.load(open(os.path.join(ROOT,'models','rec_ninja.json'),encoding='utf-8'))
    out=[];ok=0;skip=0;stats=[]
    for seq,meta in zip(seqs,metas):
        fn=meta[0]
        rec=nj.get(fn)
        if not rec or not rec.get('me'):
            skip+=1; out.append(None); continue
        nid=str(rec['me'][0])
        if not CT.for_ninja(nid):
            skip+=1; out.append(None); continue
        cd,tot=build(np.asarray(seq),nid)
        out.append(cd); ok+=1
        stats.append((nid,tot))
    pickle.dump(out,open(os.path.join(ROOT,'.tmp','_cdseq.pkl'),'wb'))
    print('rounds ok=%d skip=%d  %.1fs'%(ok,skip,time.time()-t0))
    # 统计：有多少帧处于「有技能就绪」
    cov=[]
    for cd in out:
        if cd is None: continue
        ready=(cd<=0).any(axis=1)
        cov.append(float(ready.mean()))
    cov=np.array(cov)
    print('any-skill-ready 帧占比: mean=%.3f med=%.3f p10=%.3f p90=%.3f'%(cov.mean(),np.median(cov),np.percentile(cov,10),np.percentile(cov,90)))
    # 每槽就绪率
    allcd=np.concatenate([c for c in out if c is not None],axis=0)
    names=[n for n,_ in SLOTS]
    for k,nm in enumerate(names):
        col=allcd[:,k]
        has=(col>0).mean()
        print('  %-7s 帧占比有CD=%.3f'%(nm,has))

if __name__=='__main__': main()