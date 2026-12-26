# -*- coding: utf-8 -*-
'''calib_report.py -- 按键 -> 录像码 的共现/纯度分析

核心方法：先把按键流和录像记录做帧级互相关对齐，再对每一次按键找最近的录像记录，
统计「这个键最常对应哪个码」。这是单局内就能得出结论的直接证据，不依赖跨局差集。

用法（一组给一台录像 + 一份按键日志）：
  py -u scripts/calib_report.py --group 局1=.tmp/keys_A.csv:C:/Temp/recs/_rec/2026_12_11T17_05_00
  （可给多组，会额外打印跨局差集）
'''
import os, sys, json, argparse, bisect
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import calib_align as CA

TOL = 8     # 最近记录搜索窗口（帧）


def link(ev, keys, shift, tol=TOL):
    '''每次按键 -> 最近的录像记录。返回 [(key, frame, rec, dFrame)]。'''
    if not ev or not keys:
        return []
    tev0 = ev[0][0]
    evf = [(int(round((t - tev0) * CA.FPS)), rec) for (t, ri, rec) in ev]
    evf.sort()
    pos = [p[0] for p in evf]
    down = [(e[0], e[1]) for e in keys if e[2] == 1]
    if not down:
        return []
    tk0 = down[0][0]
    out = []
    for (t, k) in down:
        fk = int(round((t - tk0) * CA.FPS))
        f_target = fk - shift
        i = bisect.bisect_left(pos, f_target)
        best = None
        for j in (i - 1, i, i + 1):
            if 0 <= j < len(evf):
                d = abs(evf[j][0] - f_target)
                if best is None or d < best[3]:
                    best = (evf[j][0], evf[j][1], k, d)
        if best and best[3] <= tol:
            out.append((k, best[0], best[1], best[3]))
    return out


def purity(pairs):
    '''键 -> 该键命中的记录里 X 的分布与纯度。'''
    tab = {}
    for (k, fr, rec, d) in pairs:
        x = rec[2]
        d2 = tab.setdefault(k, {'n': 0, 'x': {}, 'code': {}})
        d2['n'] += 1
        d2['x'][x] = d2['x'].get(x, 0) + 1
        ck = (rec[2], rec[3], rec[4])
        d2['code'][ck] = d2['code'].get(ck, 0) + 1
    out = {}
    for k, d in tab.items():
        tot = sum(d['x'].values())
        bestx, bestn = max(d['x'].items(), key=lambda kv: kv[1])
        out[k] = {'n': d['n'], 'x': d['x'], 'code': d['code'], 'best_x': bestx, 'purity': bestn / max(1, tot)}
    return out


def code_rate(ev, rounds, xset=None):
    total = sum((r['frames'] or 0) for r in rounds) / CA.FPS or 1.0
    cnt = {}
    for (t, ri, rec) in ev:
        if xset is not None and rec[2] not in xset:
            continue
        k = rec[2]
        cnt[k] = cnt.get(k, 0) + 1
    return {k: v * 60.0 / total for k, v in cnt.items()}, total


def parse_spec(spec):
    if '=' not in spec:
        return None
    name, rest = spec.split('=', 1)
    idx = rest.lower().rfind('.csv')
    if idx < 0:
        return None
    kpath = rest[:idx + 4]
    rpath = rest[idx + 4:].lstrip(':').lstrip(';').lstrip(',')
    if not rpath:
        return None
    return name, kpath, rpath


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--group', action='append', default=[])
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--json', default='')
    a = ap.parse_args()
    if not a.group:
        print('[FAIL] 至少给一组 --group 名字=按键csv:录像路径'); return 2
    G = []
    for spec in a.group:
        p = parse_spec(spec)
        if not p:
            print('[FAIL] 格式错误 -> ' + spec); return 2
        name, kpath, rpath = p
        keys = CA.load_keys(kpath)
        rounds = CA.load_rounds(rpath)
        ev = CA.build(rounds)
        if not ev:
            print('[FAIL] %s 录像没有解出记录 -> %s' % (name, rpath)); return 2
        downs = sum(1 for e in keys if e[2] == 1)
        res = CA.align(ev, keys) if downs else None
        rate, sec = code_rate(ev, rounds)
        G.append({'name': name, 'keys': keys, 'rounds': rounds, 'ev': ev,
                  'align': res, 'rate': rate, 'sec': sec, 'downs': downs})
        print('[load] %-8s 录像 %6.1fs / %5d 记录 | 按键 %4d 次 | 对齐 %s' % (
            name, sec, len(ev), downs,
            ('shift=%d 命中=%d/%d' % (res['shift'], res['score'], res['n_key'])) if res else '无按键'))

    print('')
    for g in G:
        if not g['align']:
            continue
        pairs = link(g['ev'], g['keys'], g['align']['shift'])
        pu = purity(pairs)
        print('=== %s：按键 -> 码的对应（对齐 shift=%d，命中 %d 次按键）===' % (g['name'], g['align']['shift'], len(pairs)))
        rows = sorted(pu.items(), key=lambda kv: -kv[1]['n'])[:a.top]
        if not rows:
            print('    （没有按键落在记录窗口内）')
        for k, d in rows:
            xs = sorted(d['x'].items(), key=lambda kv: -kv[1])[:4]
            cs = sorted(d['code'].items(), key=lambda kv: -kv[1])[:5]
            print('    %-10s 命中 %-4d 主 X=%d(%.0f%%)  X 分布 %s' % (
                k, d['n'], d['best_x'], 100.0 * d['purity'], xs))
            print('               top 码 (X,Y,Z): %s' % (cs,))
        print('')

    if len(G) >= 2:
        print('=== 跨局差集（按 X 的出现速率，次/分钟）===')
        xs = sorted({x for g in G for x in g['rate']})
        hdr = '  X   ' + ''.join(['%-10s' % g['name'] for g in G])
        print(hdr)
        for x in xs:
            vals = [g['rate'].get(x, 0.0) for g in G]
            mx, mn = max(vals), min(vals)
            if mx < 0.2:
                continue
            flag = ' <<<' if (mn < 0.3 * mx and mx >= 1.0) else ''
            print('  %-4d' % x + ''.join(['%-10.2f' % v for v in vals]) + flag)
        print('')

    if a.json:
        out = [{'name': g['name'], 'sec': g['sec'], 'n_ev': len(g['ev']), 'downs': g['downs'],
                'align': g['align'], 'rate': {str(k): v for k, v in g['rate'].items()}} for g in G]
        json.dump(out, open(a.json, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
        print('[out] ' + a.json)
    return 0


if __name__ == '__main__':
    sys.exit(main())