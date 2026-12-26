# -*- coding: utf-8 -*-
"""calib_auto.py -- 一键：把最新按键日志 + 设备最新录像配起来，输出「键 -> 码」报告。

流程：
 1) 找 .tmp 下最新的 keys_*.csv
 2) 按 F8 分段标记切成若干「局」
 3) 从模拟器列出 LocalRecord，取按键采集开始之后新增的录像，拉到本地
 4) 每段按键 × 每个录像做帧级互相关对齐，取最优配对
 5) 打印每局「键 -> 主 X / 纯度 / top 码」

用法：
  py -u scripts/calib_auto.py
  py -u scripts/calib_auto.py --keys .tmp/keys_20261211_180000.csv
"""
import os, sys, glob, subprocess, datetime, argparse, json

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import calib_align as CA

ADB_CANDIDATES = [
    r'D:\leidian\LDPlayer14\adb.exe',
    r'C:\Program Files\ldplayer9box\adb.exe',
]
REC_DIR_DEV = '/sdcard/Android/data/com.tencent.KiHan/files/LocalRecord'
OUTDIR = r'C:\Temp\recs\_rec'
EVENT_X = frozenset([0, 4, 5, 6, 7])   # 每回合只出现 2~8 个不同 Y 的离散事件型记录


def find_adb():
    for p in ADB_CANDIDATES:
        if os.path.isfile(p):
            return p
    for p in os.environ.get('PATH', '').split(os.pathsep):
        q = os.path.join(p, 'adb.exe')
        if os.path.isfile(q):
            return q
    return 'adb'


def newest_keys():
    fs = glob.glob(os.path.join(ROOT, '.tmp', 'keys_*.csv'))
    if not fs:
        return None
    fs.sort(key=lambda p: os.path.getmtime(p))
    return fs[-1]


SKIP_KEYS = ('F8', 'F9')   # 分段/停止键本身不算操作
GAP_SPLIT = 45.0            # 没按 F8 时，超过这么久的空档就当成新的一局


def parse_keys(path):
    """返回 (start_abs, t0_iso, segs)。segs = [(t_start, t_end, events)]"""
    start_abs = None
    t0_iso = ''
    events = []
    splits = []
    with open(path, 'r', encoding='utf-8', errors='replace') as f:
        for line in f:
            line = line.rstrip('\n').rstrip('\r')
            if not line:
                continue
            if line.startswith('#'):
                body = line[1:].strip()
                if body.upper().startswith('START'):
                    try:
                        start_abs = float(body.split()[1])
                    except Exception:
                        pass
                elif body.upper().startswith('ISO'):
                    t0_iso = body[3:].strip()
                elif body.upper().startswith('SPLIT'):
                    parts = body.split()
                    try:
                        t = float(parts[2].split('=')[1])
                    except Exception:
                        t = 0.0
                    splits.append(t)
                continue
            p = line.split('\t')
            if len(p) < 3:
                continue
            try:
                t = float(p[0]); k = p[1]; d = int(p[2])
            except Exception:
                continue
            x = int(p[3]) if len(p) > 3 else 0
            y = int(p[4]) if len(p) > 4 else 0
            if k in SKIP_KEYS:
                continue
            events.append((t, k, d, x, y))
    tmax = max([e[0] for e in events], default=0.0)
    if not splits and events:
        # 自动分段：相邻按下间隔 > GAP_SPLIT 视为新一局
        downs = [e[0] for e in events if e[2] == 1]
        for i in range(1, len(downs)):
            if downs[i] - downs[i - 1] > GAP_SPLIT:
                splits.append(downs[i] - 0.001)
    segs = []
    if not splits:
        segs.append((0.0, tmax, events))
    else:
        bounds = [0.0] + splits
        for i in range(len(bounds)):
            a = bounds[i]
            b = bounds[i + 1] if i + 1 < len(bounds) else tmax + 1.0
            ev = [e for e in events if a <= e[0] < b]
            if any(e[2] == 1 for e in ev):
                segs.append((a, b, ev))
    return start_abs, t0_iso, segs


def list_device_records(adb):
    cmd = [adb, 'shell', "su -c 'ls -l " + REC_DIR_DEV + "'"]
    try:
        out = subprocess.run(cmd, capture_output=True, timeout=60)
    except Exception as ex:
        print('[warn] adb 列目录失败: %s' % ex)
        return []
    txt = (out.stdout or b'').decode('utf-8', 'replace')
    res = []
    for line in txt.splitlines():
        parts = line.split()
        if len(parts) < 6:
            continue
        name = parts[-1]
        try:
            dt = datetime.datetime.strptime(name, '%Y_%m_%dT%H_%M_%S')
        except Exception:
            continue
        try:
            size = int(parts[4])
        except Exception:
            size = -1
        res.append((name, dt, size))
    res.sort(key=lambda x: x[1])
    return res


def pull(adb, name):
    if not os.path.isdir(OUTDIR):
        os.makedirs(OUTDIR)
    dst = os.path.join(OUTDIR, name)
    if os.path.isfile(dst) and os.path.getsize(dst) > 1000:
        return dst
    src = REC_DIR_DEV + '/' + name
    try:
        subprocess.run([adb, 'pull', src, dst], capture_output=True, timeout=180)
    except Exception as ex:
        print('[warn] pull %s 失败: %s' % (name, ex))
        return None
    return dst if os.path.isfile(dst) else None


class Tee(object):
    """同时写屏幕和文件，便于直接把结果发回。"""
    def __init__(self, path):
        self.f = open(path, 'w', encoding='utf-8')
        self.out = sys.stdout

    def write(self, s):
        self.out.write(s)
        self.f.write(s)
        self.f.flush()

    def flush(self):
        self.out.flush()
        self.f.flush()


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--keys', default='')
    ap.add_argument('--band', type=float, default=900.0, help='录像时间早于按键开始多少秒内也算候选')
    ap.add_argument('--top', type=int, default=12)
    ap.add_argument('--out', default='')
    a = ap.parse_args()
    global _TEE
    op = a.out or os.path.join(ROOT, '.tmp', 'calib_out.txt')
    try:
        _TEE = Tee(op)
        sys.stdout = _TEE
        print('[out] ' + op)
    except Exception:
        pass

    kp = a.keys or newest_keys()
    if not kp:
        print('[FAIL] .tmp 下没有 keys_*.csv'); return 2
    print('[keys] ' + kp)
    start_abs, t0_iso, segs = parse_keys(kp)
    if start_abs is None:
        start_abs = os.path.getmtime(kp)
    print('[keys] 开始绝对时间 %.0f (%s)  分段 %d' % (start_abs, t0_iso, len(segs)))
    if not segs:
        print('[FAIL] 没有按到任何键，或全是松开事件'); return 2

    adb = find_adb()
    recs = list_device_records(adb)
    t_begin = datetime.datetime.fromtimestamp(start_abs)
    cand = [(n, dt) for (n, dt, sz) in recs if dt >= t_begin - datetime.timedelta(seconds=a.band)]
    print('[rec] 设备共 %d 条录像；落在采集开始之后（含 %ds 提前量）%d 条' % (len(recs), int(a.band), len(cand)))
    if not cand:
        print('[FAIL] 没有新录像。请确认：对局打完 -> 主动点「保存录像」')
        return 2

    paths = []
    for (n, dt) in cand:
        p = pull(adb, n)
        if p:
            paths.append((n, dt, p))
    if not paths:
        print('[FAIL] 录像拉取失败'); return 2

    cache = {}
    for (n, dt, p) in paths:
        try:
            rounds = CA.load_rounds(p)
            ev = CA.build(rounds)
            sec = sum((r['frames'] or 0) for r in rounds) / CA.FPS
            cache[n] = (ev, sec)
        except Exception as ex:
            print('[warn] 解析 %s 失败: %s' % (n, ex))

    groups = []
    used = set()
    for si, (ta, tb, evk) in enumerate(segs):
        best = None
        for (n, dt, p) in paths:
            if n in used or n not in cache:
                continue
            ev, sec = cache[n]
            try:
                r_all = CA.align(ev, evk)
                r_ev = CA.align(ev, evk, xset=EVENT_X)
                if r_ev and r_ev['n_ev'] >= 20 and r_ev['score'] >= (r_all['score'] if r_all else 0):
                    r = r_ev
                    r['mode'] = 'event'
                else:
                    r = r_all
                    if r:
                        r['mode'] = 'all'
            except Exception:
                continue
            if not r:
                continue
            if best is None or r['score'] > best[2]['score']:
                best = (n, p, r)
        if not best:
            print('[warn] 第 %d 段没有可用录像' % (si + 1))
            continue
        n, p, r = best
        used.add(n)
        groups.append({'name': '局%d' % (si + 1), 'keys': evk, 'path': p, 'rounds': cache[n][0],
                       'align': r, 'sec': cache[n][1]})

    if not groups:
        print('[FAIL] 一段也没配上'); return 2

    print('')
    for g in groups:
        ev = CA.build(g['rounds'])
        pairs = CR_link(ev, g['keys'], g['align']['shift'])
        pu = CR_purity(pairs)
        print('=== %s  <- 录像 %s  (%.1fs, shift=%d, 对齐命中 %d/%d) ===' % (
            g['name'], os.path.basename(g['path']), g['sec'], g['align']['shift'],
            g['align']['score'], g['align']['n_key']))
        rows = sorted(pu.items(), key=lambda kv: -kv[1]['n'])[:a.top]
        if not rows:
            print('    （没有按键落在记录窗口内）')
        for k, d in rows:
            xs = sorted(d['x'].items(), key=lambda kv: -kv[1])[:4]
            cs = sorted(d['code'].items(), key=lambda kv: -kv[1])[:6]
            print('    %-10s 命中 %-4d 主 X=%s(%.0f%%)  X 分布 %s' % (
                k, d['n'], d['best_x'], 100.0 * d['purity'], xs))
            print('               top 码 (X,Y,Z): %s' % (cs,))
        print('')
    return 0


def CR_link(ev, keys, shift, tol=8):
    import bisect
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


def CR_purity(pairs):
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


if __name__ == '__main__':
    sys.exit(main())
