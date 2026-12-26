import sys,os,time,hashlib,json,numpy as np
sys.stdout.reconfigure(encoding='utf-8')
ROOT=os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0,ROOT); sys.path.insert(0,os.path.join(ROOT,'runtime'))
import nrtread as NR, addr_live as A
def rd_open(pid):
    rd=NR.open_reader('default'); rd.set_pid(pid); return rd
def segs3(pid):
    return [(lo,hi) for lo,hi in A.all_rw_segs(pid,min_mb=0.25) if (lo>>32) in (0x7b51,0x7b52,0x7b53)]
def snap_hash(rd,pid,tag):
    out={}
    t0=time.time()
    for lo,hi in segs3(pid):
        p=lo
        while p<hi:
            n=min(262144,hi-p)
            b,_=rd.read_block(p,n)
            if len(b)==n: out[p]=int.from_bytes(hashlib.blake2b(b,digest_size=8).digest(),'little')
            p+=n
    np.savez(os.path.join(ROOT,'.tmp','_h_%s.npz'%tag),addr=np.array(list(out.keys()),dtype=np.uint64),h=np.array(list(out.values()),dtype=np.uint64))
    print('SNAP %s blocks=%d %.1fs'%(tag,len(out),time.time()-t0))
def load(tag):
    z=np.load(os.path.join(ROOT,'.tmp','_h_%s.npz'%tag))
    return dict(zip(z['addr'].tolist(),z['h'].tolist()))
if __name__=='__main__':
    cmd=sys.argv[1]
    if cmd=='snap':
        rd=rd_open(int(sys.argv[3])); snap_hash(rd,int(sys.argv[3]),sys.argv[2])
    elif cmd=='diff':
        a=load(sys.argv[2]); b=load(sys.argv[3])
        ch=[k for k in set(a)&set(b) if a[k]!=b[k]]
        print('common=%d changed=%d aonly=%d bonly=%d'%(len(set(a)&set(b)),len(ch),len(set(a)-set(b)),len(set(b)-set(a))))
        np.save(os.path.join(ROOT,'.tmp','_chg_%s_%s.npy'%(sys.argv[2],sys.argv[3])),np.array(sorted(ch),dtype=np.uint64))
        for k in sorted(ch)[:int(sys.argv[4]) if len(sys.argv)>4 else 20]: print('  %x'%k)
    elif cmd=='deep':
        rd=rd_open(int(sys.argv[3]))
        for s in sys.argv[4:]:
            a=int(s,16); b,_=rd.read_block(a,256)
            i=np.frombuffer(b[:len(b)//4*4],dtype='<i4'); f=np.frombuffer(b[:len(b)//4*4],dtype='<f4')
            print('%x i32=%s'%(a,i[:16].tolist()))
            print('   f32=%s'%[round(float(x),3) for x in f[:8]])