# -*- coding: utf-8 -*-
"""act_gate.py -- 出手机率门（人类节奏先验）：只看动作历史，预测「这一帧该不该出手」

为什么需要它：机器训练集 100% 都是动作帧（build_bc_atk 把 still/走位全丢了），
照它训出来的 BC 会每帧都出手；真人 20 小时里只有 1.36% 的帧在出手、平均 0.79 次/秒。
这个门就是在 BC 之上补回「什么时候不出手」。

用法：py -u train\act_gate.py [--pkl .tmp\_seqs.pkl] [--epochs 25] [--neg 8]
"""
import os,sys,argparse,collections,pickle,time
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import nrt_actions as NA

MOVE=set(range(0,9)); ACT=set(range(9,27)); STILL=NA.STILL
SKILL_IDS=[9,10,11,12,16,15,14]   # attack skill1 skill2 skill3 scroll summon extra
NF=1+9+1+2+7+27

def feats(seq):
    seq=np.asarray(seq,dtype=np.int64); N=len(seq)
    isact=np.isin(seq,list(ACT)).astype(np.int64)
    # 当前方向（动作帧沿用上一次的方向）
    dirs=np.where(np.isin(seq,list(MOVE)),seq, -1)
    last=-1; d=np.empty(N,dtype=np.int64)
    for i in range(N):
        if dirs[i]>=0: last=dirs[i]
        d[i]=last if last>=0 else STILL
    # 距上一次出手
    gia=np.full(N,240,dtype=np.int64); c=240
    for i in range(N):
        c=0 if isact[i] else min(240,c+1); gia[i]=c
    # 各技能距上次使用
    since=np.full((7,N),300,dtype=np.int64)
    for k,sid in enumerate(SKILL_IDS):
        c=300
        for i in range(N):
            c=0 if seq[i]==sid else min(300,c+1); since[k,i]=c
    # 窗口内出手数
    cs=np.concatenate([[0],np.cumsum(isact)])
    n30=np.array([cs[min(N,i+1)]-cs[max(0,i-29)] for i in range(N)])
    n90=np.array([cs[min(N,i+1)]-cs[max(0,i-89)] for i in range(N)])
    # 上一次动作 id
    la=np.zeros(N,dtype=np.int64); c=0
    for i in range(N):
        if isact[i]: c=seq[i]
        la[i]=c
    # ★ 全部右移一帧：第 i 行只能用第 i-1 帧及之前的信息（否则标签泄漏，首版 AUC=1.0）
    def sh1(v,init):
        v=np.asarray(v); o=np.empty_like(v); o[0]=init
        o[1:]=v[:-1]; return o
    gia=sh1(gia,240); d=sh1(d,STILL); la=sh1(la,0); n30=sh1(n30,0); n90=sh1(n90,0)
    since=np.stack([sh1(since[k],300) for k in range(7)])
    X=np.zeros((N,NF),dtype=np.float32)
    X[:,0]=np.log1p(gia)
    X[np.arange(N),1+d]=1.0
    X[:,10]=np.arange(N)/max(1,N)
    X[:,11]=np.log1p(n30); X[:,12]=np.log1p(n90)
    for k in range(7): X[:,13+k]=np.log1p(since[k])
    X[np.arange(N),20+la]=1.0
    return X,isact

def main():
    ap=argparse.ArgumentParser()
    ap.add_argument('--pkl',default=os.path.join(ROOT,'.tmp','_seqs.pkl'))
    ap.add_argument('--epochs',type=int,default=25)
    ap.add_argument('--neg',type=int,default=8,help='每个正样本保留多少负样本参与训练')
    ap.add_argument('--hidden',type=int,default=96)
    ap.add_argument('--out',default=os.path.join(ROOT,'models','act_gate.pt'))
    a=ap.parse_args()
    import torch, torch.nn as nn
    seqs,metas=pickle.load(open(a.pkl,'rb'))
    print('回合 %d'%len(seqs))
    t0=time.time()
    Xs=[];ys=[];fs=[]
    for i,(seq,mt) in enumerate(zip(seqs,metas)):
        if len(seq)<60: continue
        X,y=feats(seq); Xs.append(X); ys.append(y); fs.append(np.full(len(y),mt[0]))
    X=np.concatenate(Xs); y=np.concatenate(ys); f=np.concatenate(fs)
    print('帧 %d  1=出手 %d (%.2f%%)  特征 %d  用时 %.1fs'%(len(y),y.sum(),100.0*y.mean(),NF,time.time()-t0))
    uf=sorted(set(f)); valf=set(uf[::5])
    tr=np.array([x not in valf for x in f]); va=~tr
    print('文件 %d  train帧 %d  val帧 %d'%(len(uf),tr.sum(),va.sum()))
    # 负采样
    idx=np.where(tr)[0]; pos=idx[y[idx]==1]; neg=idx[y[idx]==0]
    rng=np.random.RandomState(0); neg=rng.choice(neg,size=min(len(neg),len(pos)*a.neg),replace=False)
    sel=np.concatenate([pos,neg]); rng.shuffle(sel)
    Xt=torch.from_numpy(X[sel]); yt=torch.from_numpy(y[sel]).float()
    net=nn.Sequential(nn.Linear(NF,a.hidden),nn.ReLU(),nn.Linear(a.hidden,a.hidden),nn.ReLU(),nn.Linear(a.hidden,1))
    opt=torch.optim.Adam(net.parameters(),lr=1e-3)
    lossf=nn.BCEWithLogitsLoss()
    bs=8192
    for ep in range(a.epochs):
        perm=torch.randperm(len(Xt))
        tot=0.0; nb=0
        for k in range(0,len(Xt),bs):
            b=perm[k:k+bs]
            opt.zero_grad(); out=net(Xt[b]).squeeze(1)
            l=lossf(out,yt[b]); l.backward(); opt.step()
            tot+=l.item(); nb+=1
        if ep%5==4 or ep==a.epochs-1: print('  ep%2d loss %.5f'%(ep,tot/max(1,nb)))
    net.eval()
    with torch.no_grad():
        pv=np.concatenate([torch.sigmoid(net(torch.from_numpy(X[i:i+200000])).squeeze(1)).numpy() for i in range(0,len(X),200000)])
    p=pv[va]; yv=y[va]; fv=f[va]
    # AUC
    order=np.argsort(p); r=np.empty(len(p),dtype=np.float64); r[order]=np.arange(1,len(p)+1)
    npos=yv.sum(); nneg=len(yv)-npos
    auc=(r[yv==1].sum()-npos*(npos+1)/2.0)/(npos*nneg)
    base=yv.mean()
    # ★ 负采样后 p 的尺度已偏（真阳:真阴 = 1:8），做一次常数截距校正再算 logloss
    alpha=(1-base)/base*8.0
    pc=p/(p+alpha*(1-p))
    ll=-(yv*np.log(pc+1e-9)+(1-yv)*np.log(1-pc+1e-9)).mean()
    ll0=-(base*np.log(base)+(1-base)*np.log(1-base))
    print('--- VAL ---')
    print('出手率 %.3f%%   AUC %.4f   校准后 logloss %.5f（基线 %.5f，改善 %.1f%%）'%(base*100,auc,ll,ll0,100*(1-ll/ll0)))
    # lift：按分数取 top-p% 时抓到多少真出手
    for pct in (1,2,5,10):
        kk=max(1,int(len(p)*pct/100.0))
        t2=np.sort(p)[::-1][kk-1]
        sel=(p>=t2)
        rec=(sel&(yv==1)).sum()/max(1,npos)
        print('    top %2d%% → 抓到真实出手的 %.1f%%（lift %.2fx）'%(pct,100*rec,rec/(pct/100.0)))
    # 密度匹配：取分数最高的 top-k% 当作「出手」
    k=int(round(base*len(p)))
    thr=np.sort(p)[::-1][k-1]
    pred=(p>=thr)
    print('按密度匹配取前 %.2f%% → 精确率 %.4f 召回率 %.4f'%(100.0*k/len(p),(pred&(yv==1)).sum()/max(1,pred.sum()),(pred&(yv==1)).sum()/max(1,npos)))
    # 时序容差：命中帧 ±3 / ±6 内是否真有出手
    hit3=0; hit6=0; npr=0
    for fn in valf:
        m=(fv==fn); ii=np.where(m)[0]
        if len(ii)==0: continue
        pp=p[ii]; yy=yv[ii]
        kk=int(round(yy.mean()*len(pp)))
        if kk<1: continue
        t2=np.sort(pp)[::-1][kk-1]; fire=np.where(pp>=t2)[0]
        posf=np.where(yy==1)[0]
        if len(posf)==0: continue
        for x in fire:
            npr+=1
            if np.min(np.abs(posf-x))<=3: hit3+=1
            if np.min(np.abs(posf-x))<=6: hit6+=1
    print('时序容差：出手点 %d 个，±3 帧命中 %.1f%%，±6 帧命中 %.1f%%'%(npr,100.0*hit3/max(1,npr),100.0*hit6/max(1,npr)))
    torch.save({'sd':net.state_dict(),'nf':NF,'hidden':a.hidden,'auc':float(auc),'base':float(base)},a.out)
    print('已存 %s'%a.out)

if __name__=='__main__': main()