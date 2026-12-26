# -*- coding: utf-8 -*-
"""skillgroup.bytes 解析器 + 导出 + 版本比对。

游戏每次大版本更新会换一份 StreamConfig/skillgroup.bytes，忍者数值可能调整。
本模块负责：读 bytes -> 解析成 {忍者id: {槽位尾号: {name, slot, cd_frames, ...}}} -> 写 models/skillgroup_cd.json。
配合 scripts/cd_refresh.py 做「拉设备新文件 + 与旧表比对」。
"""
import struct, json, os, hashlib, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT = os.path.join(ROOT, 'models', 'skillgroup_cd.json')

SLOT = {'0101': 'attack', '0301': 'skill1', '0201': 'skill2', '0401': 'skill3',
        '0501': 'scroll', '0601': 'summon', '0801': 'extra1', '0901': 'sub',
        '1001': 'combo1'}
FPS = 30.0


def _rv(buf, i):
    s = 0; r = 0
    while True:
        c = buf[i]; i += 1; r |= (c & 0x7f) << s; s += 7
        if not (c & 0x80): return r, i


def _fields(buf):
    i = 0; n = len(buf); out = []
    while i < n:
        t, i = _rv(buf, i); tag = t >> 3; wt = t & 7
        if wt == 0: v, i = _rv(buf, i)
        elif wt == 2:
            L, i = _rv(buf, i); v = buf[i:i + L]; i += L
        elif wt == 5: v = buf[i:i + 4]; i += 4
        elif wt == 1: v = buf[i:i + 8]; i += 8
        else: return out
        out.append((tag, wt, v))
    return out


def _records(b):
    sec = struct.unpack('<I', b[:4])[0]
    fs = _fields(b[4 + sec:])
    recs = []; cur = None
    for t, w, v in fs:
        if t == 1 and w == 0:
            if cur is not None: recs.append(cur)
            cur = {'id': v}
        elif cur is not None:
            cur.setdefault(t, []).append((w, v))
    if cur is not None: recs.append(cur)
    return recs


def _blocks(rec):
    out = []
    for w, v in rec.get(13, []):
        if not isinstance(v, (bytes, bytearray)): continue
        try: sub = _fields(v)
        except Exception: continue
        for t, wt, x in sub:
            if t == 1 and isinstance(x, (bytes, bytearray)):
                try: out.append(_fields(x))
                except Exception: pass
    return out


def _name(rec):
    for w, v in rec.get(2, []):
        if isinstance(v, (bytes, bytearray)):
            try: return v.decode('utf-8')
            except Exception: return ''
    return ''


def parse(path):
    """读 skillgroup.bytes，返回 (meta, table)。"""
    b = open(path, 'rb').read()
    recs = _records(b)
    table = {}
    for rec in recs:
        s = str(rec['id'])
        if len(s) != 9: continue
        ninja, tail = s[:5], s[5:]
        bl = _blocks(rec)
        f30 = [v for bf in bl for t, w, v in bf if t == 30 and w == 0]
        cd = f30[0] if f30 else None
        if cd is None and not bl: continue
        table.setdefault(ninja, {})[tail] = {
            'name': _name(rec),
            'slot': SLOT.get(tail),
            'cd_frames': cd,
            'cd_sec': round(cd / FPS, 1) if cd else None,
            'nblocks': len(bl),
        }
    meta = {
        'src': os.path.basename(path),
        'src_bytes': len(b),
        'sha256': hashlib.sha256(b).hexdigest()[:16],
        'parsed_at': time.strftime('%Y-%m-%d %H:%M:%S'),
        'n_records': len(recs),
        'note': 'cd_frames=null 表示配置未写 CD（多为奥义/召唤/子技能；奥义还需满奥义点才能放）',
    }
    return meta, table


def export(path, out=OUT):
    meta, table = parse(path)
    payload = {'_meta': meta}
    payload.update(table)
    os.makedirs(os.path.dirname(out), exist_ok=True)
    json.dump(payload, open(out, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    return meta, table


def load(path=OUT):
    d = json.load(open(path, encoding='utf-8'))
    meta = d.pop('_meta', {})
    return meta, d


def diff(old, new):
    """比较两份表，返回 (added, removed, changed)。changed 每项 (ninja, tail, name, old_cd, new_cd)。"""
    added = []; removed = []; changed = []
    for nid in sorted(new):
        for tail, e in sorted(new[nid].items()):
            o = old.get(nid, {}).get(tail)
            if o is None:
                added.append((nid, tail, e.get('name'), e.get('cd_frames')))
                continue
            if o.get('cd_frames') != e.get('cd_frames') or o.get('name') != e.get('name'):
                changed.append((nid, tail, e.get('name'), o.get('cd_frames'), e.get('cd_frames'), o.get('name')))
    for nid in sorted(old):
        for tail, e in sorted(old[nid].items()):
            if tail not in new.get(nid, {}):
                removed.append((nid, tail, e.get('name'), e.get('cd_frames')))
    return added, removed, changed


def sec(v):
    return '-' if v is None else '%.1f' % (v / FPS)


def main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--bytes', default=r'C:\\Temp\\skillgroup.bytes')
    ap.add_argument('--out', default=OUT)
    ap.add_argument('--diff', action='store_true', help='与现有 out 比对')
    ap.add_argument('--top', type=int, default=40)
    a = ap.parse_args()
    oldmeta, old = (None, None)
    if a.diff and os.path.exists(a.out):
        try: oldmeta, old = load(a.out)
        except Exception: old = None
    meta, table = export(a.bytes, a.out)
    print('parsed %s  %d B  sha=%s  records=%d  ninjas=%d' % (meta['src'], meta['src_bytes'], meta['sha256'], meta['n_records'], len(table)))
    if old is not None and oldmeta is not None:
        print('old table: parsed_at=%s sha=%s ninjas=%d' % (oldmeta.get('parsed_at'), oldmeta.get('sha256'), len(old)))
        added, removed, changed = diff(old, table)
        print('ADDED %d  REMOVED %d  CHANGED %d' % (len(added), len(removed), len(changed)))
        for row in changed[:a.top]:
            nid, tail, nm, oc, nc, onm = row
            flag = ''
            if onm != nm: flag = '  (name: %s -> %s)' % (onm, nm)
            print('  CHG %s %s %-24s %s s -> %s s%s' % (nid, tail, str(nm), sec(oc), sec(nc), flag))
        for row in removed[:a.top]:
            print('  DEL %s %s %s (%s s)' % (row[0], row[1], row[2], sec(row[3])))
        for row in added[:a.top]:
            print('  NEW %s %s %s (%s s)' % (row[0], row[1], row[2], sec(row[3])))
    else:
        print('(no previous table to diff)')


if __name__ == '__main__':
    main()