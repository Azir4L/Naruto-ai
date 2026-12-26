# -*- coding: utf-8 -*-
# 对局/逐帧质量预筛（启发式，不依赖人工标签）。
# 口径（2026-12-17 定；同日 17:3x 修正 dead 字节语义）：
# - dead 是 i32（P_DEAD=0x379）跨 0x379..0x37c 四字节：**只有低字节 (v & 0xff) 才是真死亡标志**；
#   byte3（0x37c，bit24 起，如 16777216）是对手受击/硬直标志，不是死亡，不得判坏帧。
# - 逐帧坏帧：任一方的低字节 dead 非零，或 hp 任一方 <=0（含读取抖动的瞬时 0，一并剔除）。
# - 整局垃圾局：有效帧 hp 全程无变化（hpch==0，疑似木桩/训练场，不代表真实对局分布）或有效帧 < 20。
# - 其余为 ok。坏帧只影响对应样本，不整局丢弃；坏行仍保留在 rows 里（观测需要前后拍）。
# 用法：
#   py scripts/live_quality.py            # 体检并写 reports/live_quality.json + reports/LIVE_QUALITY.md
#   py scripts/live_quality.py --quiet    # 只写文件，不打印表
import os, sys, json, glob, argparse
_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, _HERE)
import live_to_npz as LN

MIN_ROWS_OK = 20

def is_dead(v):
    """真死亡位：只认 i32 低字节（0x379）。byte3(0x37c) 是受击/硬直标志，不是死亡。"""
    try:
        return bool(int(v) & 0xff)
    except (TypeError, ValueError):
        return False


def hurt_flag(v):
    """对手受击/硬直字节：i32 的 byte3（0x37c），bit24 起。"""
    try:
        return bool((int(v) >> 24) & 0xff)
    except (TypeError, ValueError):
        return False


def row_bad(r):
    d = r.get('dead') or [0, 0]
    if any(is_dead(x) for x in d):
        return True
    h = r.get('hp') or [1, 1]
    if h[0] is None or h[1] is None:
        return False
    return h[0] <= 0 or h[1] <= 0

def hp_changes(rows):
    return sum(1 for i in range(1, len(rows)) if (rows[i].get('hp') or []) != (rows[i - 1].get('hp') or []))

def _frozen_key(r):
    pos = r.get('pos') or [[], []]
    p0 = tuple(round(float(x), 2) for x in (pos[0] or [])[:1]) + tuple(round(float(x), 2) for x in (pos[0] or [])[2:3])
    p1 = tuple(round(float(x), 2) for x in (pos[1] or [])[:1]) + tuple(round(float(x), 2) for x in (pos[1] or [])[2:3])
    return (tuple(r.get('hp') or ()), p0, p1, tuple(r.get('aid') or ()), tuple(r.get('atk') or ()), tuple(r.get('in') or ()))

def quality_of(rows):
    n = len(rows)
    reasons = []
    if n < MIN_ROWS_OK:
        reasons.append('too_short')
    ch = hp_changes(rows) if n else 0
    bad_rows = [i for i, r in enumerate(rows) if row_bad(r)]
    if n and ch == 0:
        reasons.append('hp_static')
    verdict = 'garbage' if reasons else 'ok'
    max_frozen = 0; i = 0
    while i < n:
        k = _frozen_key(rows[i]); j = i + 1
        while j < n and _frozen_key(rows[j]) == k:
            j += 1
        if j - i > max_frozen:
            max_frozen = j - i
        i = j
    return {'verdict': verdict, 'reasons': reasons, 'bad_rows': bad_rows, 'stats': {
        'rows': n, 'hp_changes': ch, 'bad_rows_n': len(bad_rows), 'max_frozen': max_frozen,
        'secs': round(float(rows[-1].get('t', 0.0) - rows[0].get('t', 0.0)), 1) if n else 0.0}}

def scan(glob_pat='.cap/live/live-*.jsonl'):
    files = sorted(p for p in glob.glob(os.path.join(LN._ROOT, glob_pat)) if not p.endswith('.input.jsonl'))
    out = []
    for p in files:
        rows = LN.load_frames(p)
        q = quality_of(rows)
        q['file'] = os.path.basename(p)
        out.append(q)
    return out

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--glob', default='.cap/live/live-*.jsonl')
    ap.add_argument('--out', default='reports/live_quality.json')
    ap.add_argument('--md', default='reports/LIVE_QUALITY.md')
    ap.add_argument('--quiet', action='store_true')
    a = ap.parse_args()
    rep = scan(a.glob)
    g = [x for x in rep if x['verdict'] == 'garbage']
    ok = [x for x in rep if x['verdict'] == 'ok']
    tot_rows = sum(x['stats']['rows'] for x in rep)
    bad_rows = sum(x['stats']['bad_rows_n'] for x in rep)
    lines = ['# 对局质量预筛 ' + os.path.basename(a.out), '',
             '- 扫描 %d 局（%d 帧）；ok %d 局，garbage %d 局（hp 全程不变 / 有效帧过短）' % (len(rep), tot_rows, len(ok), len(g)),
             '- 逐帧坏帧（dead 低字节任一非零 / hp 任一<=0）：%d 帧（%.2f%%）；byte3=受击位不计坏帧' % (bad_rows, 100.0 * bad_rows / max(1, tot_rows)),
             '- 口径见 scripts/live_quality.py 文件头；这是启发式预筛，不是人工质量标签。', '',
             '## garbage 局（整局不进训练）', '',
             '| 文件 | 帧数 | 秒 | hp变化 | 坏帧 | 原因 |', '|---|---|---|---|---|---|']
    for x in sorted(g, key=lambda x: -x['stats']['rows']):
        s = x['stats']
        lines.append('| %s | %d | %.1f | %d | %d | %s |' % (x['file'], s['rows'], s['secs'], s['hp_changes'], s['bad_rows_n'], ','.join(x['reasons'])))
    lines += ['', '## ok 局里坏帧最多的 20 局（只剔坏帧，不弃局）', '',
              '| 文件 | 帧数 | 坏帧 | hp变化 | 最长冻结段 |', '|---|---|---|---|---|']
    for x in sorted(ok, key=lambda x: -x['stats']['bad_rows_n'])[:20]:
        s = x['stats']
        lines.append('| %s | %d | %d | %d | %d |' % (x['file'], s['rows'], s['bad_rows_n'], s['hp_changes'], s['max_frozen']))
    os.makedirs(os.path.join(LN._ROOT, os.path.dirname(a.out)), exist_ok=True)
    with open(os.path.join(LN._ROOT, a.out), 'w', encoding='utf-8') as f:
        json.dump({'files': rep, 'summary': {'sessions': len(rep), 'ok': len(ok), 'garbage': len(g), 'rows': tot_rows, 'bad_rows': bad_rows}}, f, ensure_ascii=False, indent=1)
    with open(os.path.join(LN._ROOT, a.md), 'w', encoding='utf-8') as f:
        f.write(chr(10).join(lines) + chr(10))
    if not a.quiet:
        for x in sorted(g, key=lambda x: -x['stats']['rows']):
            s = x['stats']
            print('%-34s %-8s rows=%-5d bad=%-4d hpch=%-4d frozen=%-4d %s' % (x['file'], x['verdict'], s['rows'], s['bad_rows_n'], s['hp_changes'], s['max_frozen'], ','.join(x['reasons'])))
    print('[live_quality] %d 局：ok %d / garbage %d；坏帧 %d / %d（%.2f%%）→ %s , %s' % (len(rep), len(ok), len(g), bad_rows, tot_rows, 100.0 * bad_rows / max(1, tot_rows), a.out, a.md))

if __name__ == '__main__':
    main()