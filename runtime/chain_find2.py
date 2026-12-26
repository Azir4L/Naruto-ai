# -*- coding: utf-8 -*-
"""快速精确指针链：holder 的 8 字节值精确等于目标；逐级上溯直到命中 file-backed 模块段。"""
import os, sys, json, argparse
import numpy as np
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'runtime'))
from runtime import addr_live as A, nrtread as NR
CHUNK = 256 * 1024

def maps(pid):
    out = []
    for m in A.maps(pid):
        lo, hi = int(m[0]), int(m[1])
        out.append((lo, hi, m[2] if len(m) > 2 else '', m[3] if len(m) > 3 else ''))
    return out

def where(mp, x):
    for lo, hi, p, s in mp:
        if lo <= x < hi:
            return p, (s or '(anon)')
    return '?', '(unmapped)'

def scan(rd, pid, tarr, min_mb=0.25, cap=6000, verbose=True):
    lo_t, hi_t = int(tarr[0]), int(tarr[-1])
    hits = []
    segs = A.all_rw_segs(pid, min_mb=min_mb)
    if verbose:
        print('[scan] segs=%d targets=%d' % (len(segs), len(tarr)), flush=True)
    for si, (lo, hi) in enumerate(segs):
        a = lo
        while a < hi:
            n = min(CHUNK, hi - a)
            try:
                b, bad = rd.read_block(a, n)
            except Exception:
                a += n; continue
            k = len(b) // 8
            if k:
                v = np.frombuffer(b[:k*8], dtype='<i8')
                m = (v >= lo_t) & (v <= hi_t)
                if m.any():
                    cand = v[m]
                    pos = np.nonzero(m)[0]
                    j = np.searchsorted(tarr, cand)
                    j = np.clip(j, 0, len(tarr)-1)
                    ok = tarr[j] == cand
                    for p, c in zip(pos[ok], cand[ok]):
                        hits.append((a + int(p)*8, int(c)))
                        if len(hits) >= cap:
                            return hits
            a += n
        if verbose and si and si % 200 == 0:
            print('   ..seg %d/%d hits=%d' % (si, len(segs), len(hits)), flush=True)
    return hits

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--addr', required=True)
    ap.add_argument('--depth', type=int, default=4)
    ap.add_argument('--cap', type=int, default=6000)
    ap.add_argument('--offsets', default='0')
    a = ap.parse_args()
    pid = A.pid(soft=True)
    rd = NR.open_reader('default'); rd.set_pid(pid)
    mp = maps(pid)
    named = [(lo, hi, p, s) for lo, hi, p, s in mp if s]
    base = int(a.addr, 16)
    offs = [int(o, 0) for o in a.offsets.split(',')]
    cur = [base + o for o in offs]
    print('pid %s  target %s  named_segs=%d' % (pid, hex(base), len(named)), flush=True)
    print('target seg:', where(mp, base), flush=True)
    for lo, hi, p, s in named[:12]:
        print('   mod 0x%x-0x%x %-6s %s' % (lo, hi, p, s), flush=True)
    for d in range(1, a.depth + 1):
        tarr = np.array(sorted(set(cur)), dtype=np.int64)
        hits = scan(rd, pid, tarr, cap=a.cap)
        print('[depth %d] exact_refs=%d' % (d, len(hits)), flush=True)
        if not hits:
            break
        best = []
        for h, v in hits:
            p, s = where(mp, h)
            if '(anon)' not in s and '?' not in p and 'unmapped' not in s:
                best.append((h, v, s))
        print('   in module segs: %d' % len(best), flush=True)
        for h, v, s in best[:20]:
            print('   ANCHOR holder=0x%x -> 0x%x  off=%+d  %s' % (h, v, v - tarr[0], s), flush=True)
        by_seg = {}
        for h, v in hits:
            p, s = where(mp, h)
            by_seg.setdefault(s, [0, h])
            by_seg[s][0] += 1
        for s, (c, hh) in sorted(by_seg.items(), key=lambda kv: -kv[1][0])[:6]:
            print('   seg %-40s refs=%-5d eg 0x%x' % (s[:40], c, hh), flush=True)
        if best:
            print('[ANCHOR at depth %d]' % d, flush=True)
            break
        cur = sorted({h for h, _ in hits})[:a.cap]
        print('   next targets=%d' % len(cur), flush=True)

if __name__ == '__main__':
    main()