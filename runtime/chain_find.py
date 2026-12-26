# -*- coding: utf-8 -*-
"""指针链发现：给定目标地址，向上找「谁指向它」，直到锚在模块段（file-backed）上。"""
import os, sys, json, argparse, collections
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))
from runtime import addr_live as A, nrtread as NR

CHUNK = 256 * 1024

def segs_rw(pid, min_mb=0.25):
    return A.all_rw_segs(pid, min_mb=min_mb)

def scan_refs(rd, pid, targets, window=0x4000, min_mb=0.25, verbose=False):
    ts = sorted(targets)
    lo_t, hi_t = ts[0] - window, ts[-1] + window
    tarr = np.array(ts, dtype=np.int64)
    hits = []
    segs = segs_rw(pid, min_mb)
    if verbose:
        print('[scan] segs=%d targets=%d' % (len(segs), len(ts)))
    for si, (lo, hi) in enumerate(segs):
        a = lo
        while a < hi:
            n = min(CHUNK, hi - a)
            try:
                b, bad = rd.read_block(a, n)
            except Exception:
                a += n; continue
            if len(b) >= 8:
                v = np.frombuffer(b[:len(b)//8*8], dtype='<i8')
                m = (v >= lo_t) & (v <= hi_t)
                if m.any():
                    idx = np.nonzero(m)[0]
                    for i in idx:
                        p = int(v[i])
                        j = int(np.searchsorted(tarr, p))
                        for jj in (j-1, j):
                            if 0 <= jj < len(tarr) and abs(p - int(tarr[jj])) <= window:
                                hits.append((a + int(i)*8, p, abs(p - int(tarr[jj])), p - int(tarr[jj])))
                                break
            a += n
        if verbose and si % 100 == 0:
            print('  seg %d/%d hits=%d' % (si, len(segs), len(hits)), flush=True)
    return hits

def seg_name(rd, pid, addr):
    try:
        for s in A.maps(pid):
            if s[0] <= addr < s[1]:
                return s
    except Exception:
        pass
    return None

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--addr', required=True)
    ap.add_argument('--depth', type=int, default=3)
    ap.add_argument('--max-refs', type=int, default=400)
    ap.add_argument('--window', type=lambda x: int(x, 0), default=0x4000)
    a = ap.parse_args()
    pid = A.pid(soft=True)
    rd = NR.open_reader('default'); rd.set_pid(pid)
    print('pid', pid, 'target', a.addr)
    cur = [int(a.addr, 16)]
    for d in range(1, a.depth + 1):
        hits = scan_refs(rd, pid, cur, window=a.window, verbose=True)
        print('[depth %d] refs=%d' % (d, len(hits)), flush=True)
        if not hits:
            break
        hits.sort(key=lambda t: t[2])
        for h in hits[:25]:
            s = seg_name(rd, pid, h[0])
            print('   holder=0x%x  ->  0x%x  d=%d  seg=%s' % (h[0], h[1], h[3], s), flush=True)
        cur = list({h[0] for h in hits})
        if len(cur) > a.max_refs:
            cur = sorted(cur)[:a.max_refs]
        json.dump({'pid': pid, 'level': d, 'holders': ['0x%x' % x for x in cur]},
                  open(os.path.join(ROOT, '.tmp', '_chain_L%d.json' % d), 'w'), indent=0)

if __name__ == '__main__':
    main()