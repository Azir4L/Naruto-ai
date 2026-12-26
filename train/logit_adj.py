# -*- coding: utf-8 -*-
"""logit_adj.py -- 把 BC 输出的动作分布校准到真人分布（纯后处理，不改网络权重）。

背景：机器训练集 100% 是动作帧，且 skill3 占 20.5%（真人 3.2%）、c3c2 占 4.9%（真人 0%）。
照它训出的 BC 输出分布距真人 TVD=0.44 —— 模型学会了「出招瞬间长什么样」，
但没学会「人多久出一次手、出哪个招」。

两步校准：
  1. cw=prior   —— 训练时按真人类别占比加损失权重（scripts/pipeline.py --cw prior）
  2. logit bias —— 训练后在 logits 上加 per-class 偏置，把 argmax 分布对齐到真人比例

偏置只在 train 上拟合（IPF 迭代），val 只用于评估。
alpha 是强度旋钮：1.0=分布完全对齐真人（acc 掉最多），0=不校准。
"""
import os,sys,json
import numpy as np
import torch, torch.nn.functional as F

ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'train'))
import importlib.util as _iu
_spec=_iu.spec_from_file_location('pipe_scripts',os.path.join(ROOT,'scripts','pipeline.py'))
P=_iu.module_from_spec(_spec); _spec.loader.exec_module(P)
from train_ppo import PolicyNet

NC=27
NAME={0:'N',1:'NE',2:'E',3:'SE',4:'S',5:'SW',6:'W',7:'NW',8:'still',9:'attack',10:'skill1',
      11:'skill2',12:'skill3',13:'sub',14:'extra',15:'summon',16:'scroll',17:'c1a',18:'c1c2',
      19:'c2a',20:'c3c2',21:'c3a',22:'ult_a',23:'ult_b',24:'ult_c',25:'c1La',26:'c3La'}


def apply_bias(z,b,alpha=1.0):
    zz=z+alpha*np.asarray(b,dtype=np.float64)
    zz=zz-zz.max(1,keepdims=True)
    e=np.exp(zz)
    return e/e.sum(1,keepdims=True)


def fit_bias(zt,human,iters=80):
    """IPF：反复把各类的平均概率推向人类比例。人类为 0 的类给固定小惩罚。"""
    b=np.zeros(NC)
    for _ in range(iters):
        cur=apply_bias(zt,b,1.0).mean(0)
        for c in range(NC):
            if human[c]<=0:
                b[c]-=0.35
            else:
                b[c]+=0.5*np.log(max(human[c],1e-9)/max(cur[c],1e-9))
        b-=b.max()
    return b


def train_z(S,A,tr,va,cw,seed=0,epochs=40,hidden=128):
    torch.manual_seed(seed); np.random.seed(seed)
    rng=np.random.RandomState(1000+seed)
    net=PolicyNet(state_dim=S.shape[1],num_actions=NC,hidden=hidden)
    opt=torch.optim.AdamW(net.parameters(),lr=1e-3,weight_decay=1e-4)
    sch=torch.optim.lr_scheduler.CosineAnnealingLR(opt,T_max=epochs)
    St,At=torch.from_numpy(S),torch.from_numpy(A)
    for ep in range(epochs):
        net.train(); perm=rng.permutation(tr)
        for s0 in range(0,len(perm),64):
            b=perm[s0:s0+64]
            if len(b)<2: continue
            lo,_=net(St[b]); loss=F.cross_entropy(lo,At[b],weight=cw)
            opt.zero_grad(); loss.backward()
            torch.nn.utils.clip_grad_norm_(net.parameters(),5.0); opt.step()
        sch.step()
    net.eval()
    with torch.no_grad():
        return net(St[tr])[0].numpy().astype(np.float64), net(St[va])[0].numpy().astype(np.float64)


def report(p,yv,human,alpha=None):
    pr=p.argmax(1)
    rec=[float((pr[yv==c]==c).mean()) for c in np.unique(yv)]
    tag='' if alpha is None else 'alpha=%.2f  '%alpha
    print('%sTVD=%.4f  balacc=%.4f  acc=%.4f'%(tag,P.tvd(p.mean(0),human),float(np.mean(rec)),float((pr==yv).mean())))
    return float(np.mean(rec))


def main():
    S,A,G=P.load_pool(os.path.join(ROOT,'data','_ab_all380.npz'))
    files=[P.file_of(g) for g in G]
    vf=set(json.load(open(os.path.join(ROOT,'data','val_split.json'),encoding='utf-8'))['val_files'])
    va=np.array([i for i,f in enumerate(files) if f in vf])
    tr=np.array([i for i,f in enumerate(files) if f not in vf])
    human=P.human_prior_dist(NC)
    cw=P.human_prior_weights(NC)
    yv=A[va].astype(int)
    lab=np.bincount(yv,minlength=NC)/len(yv)
    print('参照线：')
    print('  val 标签本身      TVD=%.4f  ← 数据天花板'%P.tvd(lab,human))
    print('  多数类 acc=%.4f（skill3，机器集特有）'%float(lab.max()))
    print('  先验采样器 acc=%.4f（不看输入、只按真人比例瞎猜）'%float((human*lab).sum()))
    print('')
    zt,zv=train_z(S,A,tr,va,cw)
    b=fit_bias(zt,human)
    print('cw=prior 训练完，偏置强度扫描：')
    for alpha in (0.0,0.25,0.5,0.75,1.0):
        report(apply_bias(zv,b,alpha),yv,human,alpha)
    print('')
    alpha=0.5
    p=apply_bias(zv,b,alpha)
    d=p.mean(0)
    print('alpha=%.2f 时的逐类对比：'%alpha)
    print('%-9s %8s %8s'%('类','模型%','真人%'))
    for c in range(NC):
        if d[c]>0.004 or human[c]>0.004:
            print('%-9s %7.1f%% %7.1f%%'%(NAME.get(c,'?'),100*d[c],100*human[c]))
    np.save(os.path.join(ROOT,'models','logit_bias.npy'),b.astype(np.float32))
    json.dump({'bias':[round(float(x),4) for x in b],'alpha_default':alpha,
               'tvd_curve':{str(a):round(P.tvd(apply_bias(zv,b,a).mean(0),human),4) for a in (0,0.25,0.5,0.75,1.0)}},
              open(os.path.join(ROOT,'models','logit_bias.json'),'w',encoding='utf-8'),ensure_ascii=False,indent=1)
    print('')
    print('[ok] -> models/logit_bias.npy + models/logit_bias.json')


if __name__=='__main__':
    main()