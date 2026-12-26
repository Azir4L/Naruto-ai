# -*- coding: utf-8 -*-
"""rec_actionize.py -- vkey 流 -> 27 维动作序列（真人，逐帧）"""
import os,sys,bisect,collections,time,pickle
import numpy as np
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import rec_vkey as RV
SRC=r'C:\Temp\recs\_rec'; FPS=30.0
PRESS={0x02:'A',0x03:'D',0x07:'W',0x0b:'J',0x65:'U',0x64:'I',0x66:'O',0x67:'K',0x68:'L'}
UP={0x09:'A',0x0a:'D',0x08:'WS',0x12:'J',0x6f:'U',0x6e:'I',0x70:'O',0x71:'K',0x72:'L'}
# ★ 2026-12-11 修正：旧映射 K->15/L->14 与 nrt_actions 的 SCROLL=16/SUMMON=15 整体错位一格
BTN={'J':9,'U':10,'I':11,'O':12,'K':16,'L':15}   # J=ATTACK U=SKILL1 I=SKILL2 O=SKILL3 K=SCROLL L=SUMMON
COMBO={('U','J'):17,('U','I'):18,('I','J'):19,('O','I'):20,('O','J'):21}
HOLD={('U','I'):22,('I',None):23,('O','I'):24,('U','J'):25,('O','J'):26}
SKILLBITS=[('J',1),('I',2),('U',4),('O',8),('K',32),('L',64)]
def dir_of(a,d,w,s):
    x=(1 if d else 0)-(1 if a else 0)
    y=(1 if w else 0)-(1 if s else 0)
    if x==0 and y==0: return 8
    return {(0,1):0,(1,1):1,(1,0):2,(1,-1):3,(0,-1):4,(-1,-1):5,(-1,0):6,(-1,1):7}[(x,y)]
def files():
    return [f for f in sorted(os.listdir(SRC)) if not f.startswith('LocalRecord') and f!='RecentSave' and os.path.isfile(os.path.join(SRC,f))]
def seq_round(nf,pay,unk):
    a,vk=RV.parse_round(pay); merged=RV.frame_index(a)
    if not merged: return None
    pos=[m[0] for m in merged]; frm=[m[1] for m in merged]
    evs=[]
    for (pp,c,st) in vk:
        k=bisect.bisect_right(pos,pp)-1
        if k<0: continue
        evs.append((int(frm[k]),c,st))
    evs.sort()
    if not evs: return None
    N=int(max(nf, evs[-1][0]+1))
    if N<30 or N>20000: return None
    # 1) 展开成 (frame, name, down) 边沿事件
    edges=[]; heldmap={}
    for (fr,c,st) in evs:
        if c in PRESS:
            nm=PRESS[c]; edges.append((fr,nm,True))
        elif c in UP:
            nm=UP[c]
            if nm=='WS': edges.append((fr,'W',False)); edges.append((fr,'S',False))
            else: edges.append((fr,nm,False))
        elif c==0x7e:
            want=set(nm for nm,bit in SKILLBITS if st&bit)
            have=set(n for n in heldmap if n in 'JIUOKL')
            for n in want-have: edges.append((fr,n,True))
            for n in have-want: edges.append((fr,n,False))
        else: unk[c]+=1
    edges.sort(key=lambda e:(e[0], 0 if e[2] else 1))
    # 2) 归一化：去重（同键未松开又按下）
    cur=set(); pressf=[]
    for (fr,nm,dn) in edges:
        fr=max(0,min(N-1,fr))
        if dn:
            if nm in cur: continue
            cur.add(nm); pressf.append((fr,nm)); heldmap[nm]=fr
        else:
            cur.discard(nm); heldmap.pop(nm,None)
    # 3) 连招/长按识别（按键对间隔 1..4 帧）
    acts=np.full(N,-1,dtype=np.int16); st=collections.Counter()
    rel={}
    for (fr,nm,dn) in edges:
        if not dn: rel.setdefault(nm,fr)
    i=0; pl=pressf
    while i<len(pl):
        fr,nm=pl[i]
        if i+1<len(pl):
            fr2,nm2=pl[i+1]; gap=fr2-fr
            # ★ gap 下限 1->0：同帧双技能键就是组合技（实测 gap=0 的技能对 1092 个，gap>=1 只有 60 个）
            #   方向键同帧对（D&W / A&D / A&W）不在 COMBO 里，不会被误判
            if 0<=gap<=4 and (nm,nm2) in COMBO:
                hd=rel.get(nm2,fr2+N)-fr2
                if hd>=27 and (nm,nm2) in HOLD: acts[fr]=HOLD[(nm,nm2)]; st['hold']+=1
                else: acts[fr]=COMBO[(nm,nm2)]; st['combo']+=1
                i+=2; continue
        key=(nm,None)
        hd=rel.get(nm,fr+N)-fr
        if hd>=27 and key in HOLD: acts[fr]=HOLD[key]; st['hold']+=1
        elif nm in BTN: acts[fr]=BTN[nm]; st['single']+=1
        i+=1
    # 4) 逐帧方向（持续态）
    out=np.full(N,8,dtype=np.int16)
    cur=set(); pj=0; lastmove=8
    ed=sorted([(fr,nm,dn) for (fr,nm,dn) in edges], key=lambda e:(e[0], 0 if e[2] else 1))
    for f in range(N):
        while pj<len(ed) and ed[pj][0]<=f:
            fr,nm,dn=ed[pj]
            if dn: cur.add(nm)
            else: cur.discard(nm)
            pj+=1
        d=dir_of('A' in cur,'D' in cur,'W' in cur,'S' in cur)
        if d!=8: lastmove=d
        out[f]=lastmove
    for f in range(N):
        if acts[f]>=0: out[f]=acts[f]
    return out, st
def main():
    t0=time.time(); seqs=[]; metas=[]; unk=collections.Counter(); ST=collections.Counter()
    for fn in files():
        try: RS=RV.rounds(os.path.join(SRC,fn))
        except Exception: continue
        for ri,(nf,pay) in enumerate(RS):
            r=seq_round(nf,pay,unk)
            if not r: continue
            out,st=r; ST.update(st)
            seqs.append(out); metas.append((fn,ri,len(out)))
    tot=sum(m[2] for m in metas)
    print('回合',len(seqs),'帧',tot,'=%.1f min'%(tot/30/60))
    print('识别: 单键 %d 连招 %d 长按 %d'%(ST['single'],ST['combo'],ST['hold']))
    print('未识别码 top12:',[(hex(k),v) for k,v in unk.most_common(12)])
    allc=collections.Counter()
    for s in seqs: allc.update(s.tolist())
    NM=['N','NE','E','SE','S','SW','W','NW','still','attack','skill1','skill2','skill3','sub','extra','summon','scroll']+['c1a','c1c2','c2a','c3c2','c3a','ult_a','ult_b','ult_c','c1La','c3La']
    for k,v in allc.most_common(30): print('  %-8s %8d  %5.2f%%'%(NM[k] if k<len(NM) else k, v, 100.0*v/tot))
    with open(os.path.join(ROOT,'.tmp','_seqs.pkl'),'wb') as f: pickle.dump((seqs,metas),f)
    print('耗时 %.0f s'%(time.time()-t0))
main()