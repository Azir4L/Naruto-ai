# -*- coding: utf-8 -*-
"""hp_mem.py -- 血量内存直读（免 actor / 免 proto 对象）。

判据来自 2026-12-11 回放态实测：
  血量在内存里是 int32 千分比（0..1000），紧邻 +4 处是常量 1000（上限），
  形态 [hp, 1000, 1000, 1000]（有的副本是 [hp, 1000, hp, 1000]）。

定位流程（必须在有人正在掉血时跑，全程同一进程同一连续窗口）：
  1) 全 rw 段扫 a[i] in 1..1000 and a[i+1]==1000
  2) 立刻做 N 次采样，只留单调不增且总降幅 >= 5 千分比的
  3) 读该地址 +-16B 上下文自证 +4/+8/+12 里有 1000

用法:
  py -u runtime\hp_mem.py --locate
  py -u runtime\hp_mem.py --read
  py -u runtime\hp_mem.py --bench
"""
import os, sys, json, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path: sys.path.insert(0, ROOT)
_RT = os.path.join(ROOT, 'runtime')
if _RT not in sys.path: sys.path.insert(0, _RT)

import numpy as np
import nrtread
import addr_live

FIELD = os.path.join(ROOT, 'models', 'hp_mem.json')
HP_MAX = 1000
CHUNK = 256 * 1024
SEGS_HI = (0x7b50, 0x7b51, 0x7b52, 0x7b53, 0x7b54)


def _segs(pid, min_mb=0.25, fast=True):
    segs = addr_live.all_rw_segs(pid, min_mb=min_mb)
    if fast:
        keep = [s for s in segs if ((int(s[0]) >> 32) & 0xffff) in SEGS_HI]
        if keep: return keep
    return segs


def scan_pairs(rd, pid, min_mb=0.25, verbose=False):
    segs = _segs(pid, min_mb=min_mb)
    t0 = time.time(); out = []
    total = sum(int(hi) - int(lo) for lo, hi in segs)
    for lo, hi in segs:
        lo = int(lo); hi = int(hi); a0 = lo
        while a0 < hi:
            n = min(CHUNK, hi - a0)
            try: b, _bad = rd.read_block(a0, n)
            except Exception: b = b''
            if len(b) == n:
                a = np.frombuffer(b, dtype='<i4'); m = len(a)
                if m >= 2:
                    k = m - 1
                    ok = (a[1:1+k] == HP_MAX) & (a[:k] >= 1) & (a[:k] <= HP_MAX)
                    idx = np.nonzero(ok)[0]
                    if idx.size: out.append(a0 + idx.astype(np.uint64) * 4)
            a0 += n
    A = np.concatenate(out) if out else np.zeros(0, dtype=np.uint64)
    if verbose:
        print('[hp_mem] 扫 %.1f s / %d 段 / %.0f MB -> (x,1000) 对 %d'
              % (time.time()-t0, len(segs), total/1048576.0, len(A)), flush=True)
    return A


def converge(rd, A, nt=10, dt=0.45, min_drop=5, cap=60000, verbose=False):
    if len(A) == 0: return np.zeros(0, dtype=np.uint64), None
    if len(A) > cap:
        A = A[np.random.RandomState(0).choice(len(A), cap, replace=False)]
    S = np.zeros((nt, len(A)), dtype=np.int64)
    for r in range(nt):
        S[r] = np.asarray(rd.read_i32([int(x) for x in A]), dtype=np.int64)
        time.sleep(dt)
    mono = np.ones(len(A), dtype=bool)
    for k in range(nt - 1): mono &= (S[k+1] <= S[k])
    drop = S[0] - S[-1]
    sel = np.nonzero(mono & (drop >= min_drop))[0]
    if verbose:
        print('[hp_mem] 采样 %dx%.2fs -> 单调降(>=%d) %d 个' % (nt, dt, min_drop, len(sel)), flush=True)
        for i in sel[:12]: print('   0x%x  %s' % (A[i], S[:, i].tolist()), flush=True)
    return A[sel], (S[:, sel] if len(sel) else None)


def verify_ctx(rd, addrs, verbose=False):
    keep = []
    for a in addrs:
        a = int(a)
        try: raw, _bad = rd.read_block(a - 16, 64)
        except Exception: continue
        if len(raw) < 64: continue
        v = np.frombuffer(raw, dtype='<i4')
        tail = [int(x) for x in v[5:9]]
        if any(x == HP_MAX for x in tail):
            keep.append(a)
            if verbose: print('   ctx 0x%x  %s' % (a, [int(x) for x in v[4:10]]), flush=True)
    return keep


def locate(min_mb=0.25, verbose=True):
    pid = int(addr_live.pid())
    rd = nrtread.open_reader(); rd.set_pid(pid)
    A = scan_pairs(rd, pid, min_mb=min_mb, verbose=verbose)
    sel, S = converge(rd, A, verbose=verbose)
    keep = verify_ctx(rd, sel, verbose=verbose)
    res = {'pid': pid, 'ts': time.time(), 'hp_max': HP_MAX,
           'addrs': ['0x%x' % a for a in keep],
           'how': 'int32 permille + (x,1000) pair + mono-decrease + ctx self-check',
           'n_scan': int(len(A)), 'n_conv': int(len(sel)), 'n_final': len(keep)}
    os.makedirs(os.path.dirname(FIELD), exist_ok=True)
    json.dump(res, open(FIELD, 'w', encoding='utf-8'), indent=1)
    if verbose: print('[hp_mem] 最终 %d 个 -> %s' % (len(keep), FIELD), flush=True)
    return res


_CACHE = {'pid': None, 'addrs': []}


def read(force=False, verbose=False):
    pid = int(addr_live.pid())
    if force or _CACHE['pid'] != pid:
        d = None
        if os.path.exists(FIELD):
            try: d = json.load(open(FIELD, encoding='utf-8'))
            except Exception: d = None
        if d and int(d.get('pid', -1)) == pid and d.get('addrs'):
            _CACHE['addrs'] = [int(x, 16) for x in d['addrs']]
        else:
            d = locate(verbose=verbose)
            _CACHE['addrs'] = [int(x, 16) for x in d.get('addrs', [])]
        _CACHE['pid'] = pid
        if not _CACHE['addrs']:
            return {'ok': False, 'pid': pid, 'values': []}
    rd = nrtread.open_reader(); rd.set_pid(pid)
    v = rd.read_i32([int(x) for x in _CACHE['addrs']])
    return {'ok': True, 'pid': pid,
            'values': [('0x%x' % a, int(x)) for a, x in zip(_CACHE['addrs'], v)]}


def bench(n=50, verbose=True):
    r = read(force=True, verbose=False)
    if not r['values']:
        print('[hp_mem] 没有可用地址', flush=True); return
    pid = r['pid']
    rd = nrtread.open_reader(); rd.set_pid(pid)
    addrs = [int(a, 16) for a, _ in r['values']]
    t0 = time.time()
    for _ in range(n): rd.read_i32(addrs)
    dt = time.time() - t0
    print('[hp_mem] bench %d 次 / %d 地址 = %.1f Hz / %.2f ms'
          % (n, len(addrs), n/dt, dt*1000.0/n), flush=True)
    print('[hp_mem] 当前值 = %s' % (r['values'],), flush=True)


def main():
    a = sys.argv[1:] or ['--read']
    if '--locate' in a: locate(verbose=True)
    elif '--bench' in a: bench()
    else:
        r = read(force=True, verbose=True)
        print('[hp_mem] pid=%d  %s' % (r['pid'], r['values']), flush=True)


if __name__ == '__main__':
    main()
