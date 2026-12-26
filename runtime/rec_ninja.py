# -*- coding: utf-8 -*-
'''rec_ninja.py -- 从 LocalRecord 录像里提取双方忍者 id（离线，不需要游戏）'''
import os,sys,json,glob,collections
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import rec_parse as RP
SRC=os.environ.get('NRT_REC_DIR') or os.path.join(ROOT, '.cap', 'rec')
OUT=os.path.join(ROOT,'models','rec_ninja.json')
ME=int(os.environ.get("NRT_OWNER_UID", "0"))

def _ninjas(path):
    b=open(path,'rb').read(); top=RP.pbs(b)
    f2=RP._get(top,2,2)
    if not f2: return []
    f1=RP._get(RP.pbs(f2),1,2)
    if not f1: return []
    out=[]
    for pv in RP._all(RP.pbs(f1),2,2):
        pf=RP.pbs(pv)
        p4=RP._get(pf,4,2)
        if not p4: continue
        p4f=RP.pbs(p4)
        uid=RP._get(p4f,1,0)
        nick=RP._get(p4f,2,2)
        f7=RP._get(p4f,7,2)
        ns=[]
        if f7:
            for nj in RP._all(RP.pbs(f7),1,2):
                nf=RP.pbs(nj)
                n1=RP._get(nf,1,2)
                if not n1: continue
                nid=RP._get(RP.pbs(n1),1,0)
                if nid: ns.append(nid//1000)
        out.append({'uid':uid,'nick':RP.sstr(nick) if nick else '','ids':ns})
    return out

def scan():
    files=[f for f in sorted(os.listdir(SRC)) if not f.startswith('LocalRecord') and f!='RecentSave']
    res={}; bad=0
    for fn in files:
        try: ps=_ninjas(os.path.join(SRC,fn))
        except Exception: bad+=1; continue
        if len(ps)<2: bad+=1; continue
        me=None; op=None
        for p in ps:
            if p['uid']==ME: me=p
        if me is None: me=ps[0]
        for p in ps:
            if p is not me: op=p; break
        res[fn]={'me':me['ids'],'opp':op['ids'] if op else [],'my_uid':me['uid'],'opp_uid':op['uid'] if op else 0}
    json.dump(res,open(OUT,'w',encoding='utf-8'),ensure_ascii=False,indent=0)
    cnt=collections.Counter()
    for v in res.values():
        if v['me']: cnt[v['me'][0]]+=1
    print('文件 %d 解析 %d 坏 %d -> %s'%(len(files),len(res),bad,OUT))
    print('我方首发忍者 top15:',cnt.most_common(15))
    return res

if __name__=='__main__': scan()