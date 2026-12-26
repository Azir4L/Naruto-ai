"use strict";
import sys,os,time,json,subprocess,numpy as np
sys.stdout.reconfigure(encoding='utf-8')
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import nrtread as NR, addr_live as A
ADB=r'D:\leidian\LDPlayer14\adb.exe'
PID=16435
SEG_HI=(0x7b51,0x7b52,0x7b53)
def segs(pid):
    return [(lo,hi) for lo,hi in A.all_rw_segs(pid,min_mb=0.25) if (lo>>32) in SEG_HI]
def stop(pid): subprocess.run([ADB,'shell','su -c "kill -STOP %d"'%pid],capture_output=True)
def cont(pid): subprocess.run([ADB,'shell','su -c "kill -CONT %d"'%pid],capture_output=True)
def snap(rd,pid,tag=''):
    out={}
    t0=time.time()
    for lo,hi in segs(pid):
        p=lo
        while p<hi:
            n=min(262144,hi-p)
            b,_=rd.read_block(p,n)
            if len(b)==n: out[p]=b
            p+=n
    dt=time.time()-t0
    print('[snap %s] blocks=%d %.1fs'%(tag,len(out),dt))
    return out
def diff(a,b,limit=400,verbose=True):
    res=[]
    common=[k for k in a if k in b]
    for k in common:
        if a[k]==b[k]: continue
        x=np.frombuffer(a[k],dtype='<i4'); y=np.frombuffer(b[k],dtype='<i4')
        m=np.nonzero(x!=y)[0]
        for j in m[:2000]:
            res.append((k+int(j)*4,int(x[j]),int(y[j])))
    print('[diff] blocks_changed=%d int32_changed=%d'%(sum(1 for k in common if a[k]!=b[k]),len(res)))
    if verbose:
        for r in res[:limit]: print('   %x  %d -> %d'%r)
    return res
if __name__=='__main__':
    mode=sys.argv[1] if len(sys.argv)>1 else 'idle'
    wait=float(sys.argv[2]) if len(sys.argv)>2 else 2.0
    rd=NR.open_reader('default'); rd.set_pid(PID)
    stop(PID); time.sleep(0.3)
    A_=snap(rd,PID,'A')
    cont(PID); time.sleep(wait); stop(PID); time.sleep(0.3)
    B_=snap(rd,PID,'B')
    cont(PID)
    res=diff(A_,B_,limit=int(sys.argv[3]) if len(sys.argv)>3 else 60)
    np.savez(os.path.join(ROOT,'.tmp','_fd_%s.npz'%mode),addr=np.array([r[0] for r in res],dtype=np.uint64),v0=np.array([r[1] for r in res],dtype=np.int32),v1=np.array([r[2] for r in res],dtype=np.int32))
    print('SAVED .tmp/_fd_%s.npz'%mode)