# -*- coding: utf-8 -*-
"""tvd_eval.py -- 训练两个配方，在同一个冻结 val 上比较「输出动作分布 vs 真人分布」的 TVD

balacc 是按机器集类别平衡召回算的；机器集 100% 是动作帧、且 skill3 占 20.5%（真人 3.2%），
所以 balacc 越高不等于越像人。这里直接量分布距离。
"""
import os,sys,json,collections
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'train'))
# ★ train/ 下也有一个 pipeline.py，会遮蔽 scripts/pipeline.py —— 必须按路径显式加载
import importlib.util as _iu
_sp=os.path.join(ROOT,'scripts','pipeline.py')
_spec=_iu.spec_from_file_location('pipe_scripts',_sp); P=_iu.module_from_spec(_spec); _spec.loader.exec_module(P)
import torch, torch.nn.functional as F
from train_ppo import PolicyNet

NAME={0:'N',1:'NE',2:'E',3:'SE',4:'S',5:'SW',6:'W',7:'NW',8:'still',9:'attack',10:'skill1',11:'skill2',12:'skill3',13:'sub',14:'extra',15:'summon',16:'scroll',17:'c1a',18:'c1c2',19:'c2a',20:'c3c2',21:'c3a',22:'ult_a',23:'ult_b',24:'ult_c',25:'c1La',26:'c3La'}

def human_prior():
    pr=json.load(open(os.path.join(ROOT,'models','rec_prior.json'),encoding='utf-8'))
    m=pr['q2_marginal']; tot=float(sum(m.values()))
    return {k:v/tot for k,v in m.items()}

def train_once(S,A,tr,va,seed,epochs=40,cw=None):
    n_cls=int(max(int(A.max())+1,27))
    torch.manual_seed(seed); np.random.seed(seed)
    rng=np.random.RandomState(1000+seed)
    net=PolicyNet(state_dim=S.shape[1],num_actions=n_cls,hidden=128)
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
    with torch.no_grad(): pr=net(St[va])[0].argmax(1).numpy()
    return pr

def tvd(pred_dist,human):
    keys=set(pred_dist)|set(human)
    return 0.5*sum(abs(pred_dist.get(k,0)-human.get(k,0)) for k in keys)

S,A,G=P.load_pool(os.path.join(ROOT,'data','_ab_all380.npz'))
files=[P.file_of(g) for g in G]
vf=set(json.load(open(os.path.join(ROOT,'data','val_split.json'),encoding='utf-8'))['val_files'])
va=np.array([i for i,f in enumerate(files) if f in vf]); tr=np.array([i for i,f in enumerate(files) if f not in vf])
n_cls=int(max(int(A.max())+1,27))
human=human_prior()
# 数据本身（val 标签）与真人的距离 —— 这是任何模型都突破不了的下界
cnt=collections.Counter(A[va].tolist()); tot=len(A[va])
d_data={NAME[k]:v/tot for k,v in cnt.items()}
print('val 标签本身 vs 真人：TVD = %.4f  ← 数据天花板（模型不可能更好）'%tvd(d_data,human))
for tag,cw in (('none',None),('prior',P.human_prior_weights(n_cls))):
    preds=[]
    for sd in (0,1,2):
        preds.append(train_once(S,A,tr,va,sd,cw=cw))
    pr=np.concatenate(preds)
    c2=collections.Counter(pr.tolist()); t2=len(pr)
    d={NAME[k]:v/t2 for k,v in c2.items()}
    acc=float((pr==A[va].repeat(3)).mean())
    print('cw=%-6s 与真人 TVD = %.4f   top: %s'%(tag,tvd(d,human),', '.join('%s %.1f%%'%(k,100*v) for k,v in sorted(d.items(),key=lambda x:-x[1])[:5])))