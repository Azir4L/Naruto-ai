# -*- coding: utf-8 -*-
"""DAgger 纠正合并：把 ai_worker --advice-log 写出的 AI 决策与侧车 input 里真人实际按下的动作对齐。

用法：
  py scripts/dagger_merge.py --advice .tmp/_dagger_advice.jsonl --out .tmp/_dagger_merged.jsonl

对齐规则（与侧车同一时间轴，行 field "t" 是会话相对秒）：
  - advice 每拍记录 row_t（AI 做出决定的这一拍的时间）
  - 在侧车 act 事件中找 row_t 之后 window_s（默认 0.45s）内第一次真人动作；若该拍前 window_pre_s
    （默认 0.1s）已有真人动作（人先按、AI 后决策看到的是旧状态），则取该动作。
  - 输出每条：session, rd, row_i, row_t, ai_action, human_action, agree(bool), dt_ms, human_long。
"""
import argparse, json, os, sys, glob
from collections import Counter, defaultdict
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'runtime'))
import live_input as LI

def load_advice(path):
    rows = []
    with open(path, encoding='utf-8') as f:
        for line in f:
            line = line.strip()
            if line:
                try: rows.append(json.loads(line))
                except Exception: pass
    return rows

def session_sidecar(session, live_dir):
    """session 可能是 'live-20261217-160117.jsonl' 或绝对路径；返回 .input.jsonl 路径。"""
    if not session: return None
    base = os.path.basename(str(session))
    if base.endswith('.input.jsonl'): ip = os.path.join(live_dir, base)
    elif base.endswith('.jsonl'): ip = os.path.join(live_dir, base[:-6] + '.input.jsonl')
    else: ip = os.path.join(live_dir, base + '.input.jsonl')
    return ip if os.path.exists(ip) else None

def join_session(advice_rows, act_events, window_s=0.45, window_pre_s=0.10):
    """返回每个 advice 行对应的真人动作或 None。act_events 需按 t 升序。"""
    evs = sorted([e for e in act_events if e.get('k') == 'act'], key=lambda e: float(e.get('t', 0.0)))
    ts = [float(e.get('t', 0.0)) for e in evs]
    out = []
    for r in advice_rows:
        t = r.get('row_t')
        if t is None: out.append(None); continue
        t = float(t)
        # 优先：同一拍/之前 window_pre_s 内最近的真人按下（人先动手）
        pre = [i for i in range(len(evs)) if -window_pre_s <= ts[i] - t <= 0.0]
        pick = None
        if pre:
            pick = max(pre, key=lambda i: ts[i])
        else:
            post = [i for i in range(len(evs)) if 0.0 < ts[i] - t <= window_s]
            if post: pick = min(post, key=lambda i: ts[i])
        if pick is None:
            out.append(None); continue
        e = evs[pick]
        try: ha = int(e.get('act'))
        except Exception: out.append(None); continue
        out.append({'human_action': ha, 'dt_ms': round((ts[pick] - t) * 1000.0, 1),
                    'human_long': bool(e.get('long')), 'human_dur': e.get('dur'),
                    'human_note': e.get('note')})
    return out

def merge(advice_path, live_dir='.cap/live', window_s=0.45, window_pre_s=0.10):
    rows = load_advice(advice_path)
    by_sess = defaultdict(list)
    for r in rows: by_sess[str(r.get('session'))].append(r)
    merged = []; stats = Counter(); per_session = {}
    for sess, rs in by_sess.items():
        ip = session_sidecar(sess, live_dir)
        if not ip:
            stats['no_sidecar'] += len(rs); continue
        meta, events = LI.load_input_file(ip)
        joined = join_session(rs, events, window_s, window_pre_s)
        n_h = 0
        for r, j in zip(rs, joined):
            if j is None:
                stats['no_human_action'] += 1; continue
            ha = j['human_action']; ai = r.get('ai_action')
            agree = (ha == ai)
            stats['agree' if agree else 'disagree'] += 1
            stats['human_long'] += int(bool(j['human_long']))
            n_h += 1
            merged.append({'session': os.path.basename(ip)[:-12] + '.jsonl', 'rd': r.get('rd'),
                           'row_i': r.get('row_i'), 'row_t': r.get('row_t'),
                           'ai_action': ai, 'ai_conf': r.get('ai_conf'), 'ai_raw_action': r.get('ai_raw_action'),
                           'human_action': ha, 'agree': agree, 'dt_ms': j['dt_ms'],
                           'human_long': j['human_long'], 'human_dur': j['human_dur']})
        per_session[os.path.basename(ip)] = n_h
    return merged, dict(stats), per_session

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--advice', default='.tmp/_dagger_advice.jsonl')
    ap.add_argument('--live-dir', default='.cap/live')
    ap.add_argument('--out', default='.tmp/_dagger_merged.jsonl')
    ap.add_argument('--window-s', type=float, default=0.45)
    ap.add_argument('--window-pre-s', type=float, default=0.10)
    a = ap.parse_args()
    merged, stats, per = merge(a.advice, a.live_dir, a.window_s, a.window_pre_s)
    with open(a.out, 'w', encoding='utf-8') as f:
        for m in merged: f.write(json.dumps(m, ensure_ascii=False) + '\n')
    n = len(merged); dis = stats.get('disagree', 0)
    print('[dagger_merge] advice=%d merged=%d agree=%d disagree=%d agree_rate=%.3f no_human=%d no_sidecar=%d sessions=%d' % (
        sum(per.values()) + stats.get('no_human_action', 0) + stats.get('no_sidecar', 0), n,
        stats.get('agree', 0), dis, stats.get('agree', 0) / max(1, n), stats.get('no_human_action', 0),
        stats.get('no_sidecar', 0), len(per)))
    json.dump({'merged': n, 'stats': stats, 'per_session': per}, open('.tmp/_dagger_merge.json', 'w'), ensure_ascii=False)

if __name__ == '__main__':
    main()
