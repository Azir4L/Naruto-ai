# -*- coding: utf-8 -*-
"""技能覆盖率审计：这一场录制里，到底哪些技能槽真的"动过"。

为什么需要它（2026-12-13）：
  obs34 尾 10 位是技能 CD 就绪位。若一场对局里只按了普攻和一技能，其余 8 位
  恒为 1（一直就绪），模型学到的就是"这 8 维没信息"—— 维度加了等于没加。
  所以录完必须先审计：哪些槽出现过 left>0（说明放过、进了 CD），哪些槽恒死。

判据（全部从 jsonl 里算，不重新扫内存）：
  槽活性  : 该槽 cdL_s[k] 至少一次 > 0，且至少一次回到 0（放过 → 转回来）
  槽使用  : 该槽 left 的"上跳"次数（0→>0 的跳变）= 释放次数
  全局活性: hp_ratio / pos / orbs 的变化次数

用法：
    py -u runtime\skill_cover.py .cap\hteach-xxx.jsonl
    py -u runtime\skill_cover.py .cap\hteach-xxx.jsonl --json out.json
"""
import sys, io, json, os, argparse

if sys.stdout.encoding and 'utf' not in sys.stdout.encoding.lower():
    sys.stdout = io.TextIOWrapper(sys.stdout.buffer, encoding='utf-8', errors='replace')

CD_SLOTS = ('attack', 'skill1', 'skill2', 'skill3', 'ult',
            'scroll', 'summon', 'sub', 'sub2')


def audit(path):
    rows = []
    with open(path, 'r', encoding='utf-8') as fh:
        for ln in fh:
            ln = ln.strip()
            if not ln:
                continue
            try:
                r = json.loads(ln)
            except Exception:
                continue
            if r.get('live_ok') is False:
                continue
            rows.append(r)
    n = len(rows)
    if not n:
        return {'file': path, 'n': 0, 'why': 'no live_ok rows'}

    per = {}
    for k in CD_SLOTS:
        vals = []
        for r in rows:
            d = r.get('cdL_s') or {}
            v = d.get(k)
            vals.append(None if v is None else float(v))
        seen_any = [v for v in vals if v is not None]
        if not seen_any:
            per[k] = {'present': False, 'used': 0, 'alive': False,
                      'max_left': None, 'n_pos': 0, 'n_zero': 0}
            continue
        n_pos = sum(1 for v in seen_any if v > 0.02)
        n_zero = sum(1 for v in seen_any if v <= 0.02)
        # 释放次数：从 <=0.02 跳到 >0.02
        used = 0
        prev = None
        for v in vals:
            if v is None:
                continue
            if prev is not None and prev <= 0.02 < v:
                used += 1
            prev = v
        per[k] = {'present': True, 'used': used,
                  'alive': bool(n_pos > 0),
                  'max_left': round(max(seen_any), 2),
                  'n_pos': n_pos, 'n_zero': n_zero}

    _SENT = object()

    def changes(get):
        c = 0
        pv = _SENT
        for r in rows:
            v = get(r)
            if pv is not _SENT and v != pv:
                c += 1
            pv = v
        return c

    glob = {
        'hp_s': changes(lambda r: (r.get('hp_ratio') or [None])[0]),
        'hp_o': changes(lambda r: (r.get('hp_ratio') or [None, None])[1]),
        'pos_s': changes(lambda r: tuple((r.get('pos') or [[]])[0] or [])),
        'pos_o': changes(lambda r: tuple(((r.get('pos') or [[], []]) + [[], []])[1] or [])),
        'orbs_s': changes(lambda r: (r.get('orbs') or [None])[0]),
        'aid_s': changes(lambda r: (r.get('aid') or [None])[0]),
        'atk_s': changes(lambda r: (r.get('atk') or [None])[0]),
    }

    n_alive = sum(1 for k, v in per.items() if v.get('alive'))
    n_used = sum(1 for k, v in per.items() if v.get('used', 0) > 0)
    return {'file': os.path.basename(path), 'n': n,
            't_span': [rows[0].get('t'), rows[-1].get('t')] if rows else None,
            'slots': per,
            'n_alive_slots': n_alive, 'n_used_slots': n_used,
            'dim_total': len(CD_SLOTS),
            'global': glob}


def show(a):
    print('=' * 68)
    print('技能覆盖率审计：%s' % a['file'])
    if a.get('n', 0) == 0:
        print('  ✗ 没有有效行（live_ok 全 False 或空文件）：%s' % a.get('why'))
        return
    sp = a.get('t_span') or [None, None]
    print('  有效拍 %d，时间 %.1f~%.1f s' % (a['n'], sp[0] or 0, sp[1] or 0))
    print('-' * 68)
    print('  %-8s %-6s %-6s %-8s %-8s %s' % ('槽', '动过', '用过', '最大CD', '>0拍数', '状态'))
    for k in CD_SLOTS:
        v = a['slots'][k]
        if not v['present']:
            print('  %-8s %-6s %-6s %-8s %-8s %s' % (k, '-', '-', '-', '-', '✗ 通道没读到'))
            continue
        state = '✓ 活' if v['alive'] else '✗ 恒死(一直就绪)'
        print('  %-8s %-6s %-6d %-8s %-8d %s'
              % (k, '是' if v['alive'] else '否', v['used'],
                 v['max_left'], v['n_pos'], state))
    print('-' * 68)
    g = a['global']
    print('  变化次数  hp_s=%s hp_o=%s pos_s=%s pos_o=%s orbs=%s aid=%s atk=%s'
          % (g['hp_s'], g['hp_o'], g['pos_s'], g['pos_o'],
             g['orbs_s'], g['aid_s'], g['atk_s']))
    print('-' * 68)
    print('  结论：CD 槽 %d/%d 动过，%d/%d 放过技能'
          % (a['n_alive_slots'], a['dim_total'], a['n_used_slots'], a['dim_total']))
    dead = [k for k in CD_SLOTS if not a['slots'][k].get('alive')]
    if dead:
        print('  恒死槽：%s' % ', '.join(dead))
        print('  → 这几个槽这局没按到，obs34 尾 10 位里它们等于常数，')
        print('    喂进模型就是 10 维里白占 %d 维。要覆盖请再录一场，专按这些键。' % len(dead))
    else:
        print('  ✓ 全部 CD 槽都动过 —— 这一场可以拿去做「加维度是否有效」的对照。')
    print('=' * 68)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('files', nargs='+')
    ap.add_argument('--json', default=None)
    a = ap.parse_args()
    outs = []
    for p in a.files:
        if not os.path.exists(p):
            print('[跳过] 不存在：%s' % p)
            continue
        r = audit(p)
        outs.append(r)
        show(r)
    if a.json:
        with open(a.json, 'w', encoding='utf-8') as fh:
            json.dump(outs, fh, ensure_ascii=False, indent=2)
        print('[json] %s' % a.json)
    # 汇总
    if len(outs) > 1:
        tot = set()
        for r in outs:
            for k in CD_SLOTS:
                if r.get('slots', {}).get(k, {}).get('alive'):
                    tot.add(k)
        print('\n[汇总] %d 个文件里，被覆盖过的槽：%s'
              % (len(outs), ', '.join(k for k in CD_SLOTS if k in tot) or '无'))
        print('[汇总] 从未覆盖：%s'
              % (', '.join(k for k in CD_SLOTS if k not in tot) or '无'))
    return 0


if __name__ == '__main__':
    sys.exit(main())
