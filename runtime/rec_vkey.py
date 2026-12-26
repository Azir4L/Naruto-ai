# -*- coding: utf-8 -*-
"""录像 vkey 事件流解析（2026-12-11 破解）

火影手游 LocalRecord 录像 = protobuf，payload 里有两套记录：
  1) 13B 状态快照  [frame%256][01][P][01][F3][03][X][Y][01][40][00][Z][W]
     每侧每 6~7 帧一条，X=采样通道、Y 低5位=该侧+1计数器。
  2) 6B  vkey 事件 [01][00][CODE][01][00][STATE]  ← 按键事件，本模块的主角

CODE 与真实按键一一对应（四局实采，日志 down 次数 == 录像码次数）：
  A=0x02/0x09  D=0x03/0x0a  W=0x07/0x08  S=0x08/?  J=0x0b/0x12
  U=0x65/0x6f  I=0x64/0x6e  O=0x66/0x70  K=0x67/0x71  L=0x68/0x72
  0x7d/0x7e/0x7c/0x74/0x6a 语义未定（疑似镜头/托管/附加参数）

帧号来源：vkey 记录本身不带帧号，用相邻 13B 快照的 frame%256 两侧独立 unwrap 后内插。
实测两回合 458/526 个锚点全部单调、vkey 推定帧号也全部单调。
"""
import os, sys, bisect
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT); sys.path.insert(0, os.path.join(ROOT, 'scripts'))
import calib_align as CA

FPS = 30.0

CODE_NAME = {}
for _c, _n in [(0x02,'A'),(0x09,'A_up'),(0x03,'D'),(0x0a,'D_up'),
               (0x07,'W'),(0x08,'W_or_S'),
               (0x0b,'J_attack'),(0x12,'J_attack_up'),
               (0x65,'U_skill1'),(0x6f,'U_skill1_up'),
               (0x64,'I_skill2'),(0x6e,'I_skill2_up'),
               (0x66,'O_skill3'),(0x70,'O_skill3_up'),
               (0x67,'K_scroll'),(0x71,'K_scroll_up'),
               (0x68,'L_summon'),(0x72,'L_summon_up'),
               (0x7d,'UNK_7d'),(0x7e,'UNK_7e'),(0x7c,'UNK_7c'),
               (0x74,'UNK_74'),(0x6a,'UNK_6a'),(0x69,'UNK_69'),(0x73,'UNK_73'),
               (0x26,'UNK_26'),(0x78,'UNK_78'),(0x6b,'UNK_6b'),(0x75,'UNK_75')]:
    CODE_NAME[_c] = _n


def rounds(path):
    """返回 [(frames, payload_bytes), ...]"""
    b = open(path, 'rb').read()
    top = CA.pbs(b)
    f3 = CA.one(top, 3, 2)
    out = []
    if not f3:
        return out
    for t, w, v in CA.pbs(f3):
        if t != 1:
            continue
        rf = CA.pbs(v)
        pay = CA.one(rf, 1, 2)
        nf = int(CA.one(rf, 2, 0) or 2000)
        if pay:
            out.append((nf, pay))
    return out


def _unwrap(seq):
    out = []; acc = 0; prev = None
    for v in seq:
        if prev is None:
            acc = v
        else:
            d = (v - prev) % 256
            if d > 128:
                d -= 256
            acc += d
        prev = v; out.append(acc)
    return out


def parse_round(pay):
    """切出 [(pos, raw_frame_byte, side)] 锚点与 [(pos, code, state)] vkey 事件。"""
    anchors = []; vks = []; i = 0; n = len(pay)
    while i + 6 <= n:
        # 13B 状态快照
        if pay[i+1] == 1 and pay[i+2] in (1, 2) and pay[i+3] == 1 and pay[i+4] == 0xF3 and pay[i+5] == 3:
            anchors.append((i, pay[i], pay[i+2])); i += 13; continue
        # 6B vkey 事件
        if pay[i] == 1 and pay[i+1] == 0 and pay[i+3] == 1 and pay[i+4] == 0 and pay[i+2] != 0:
            vks.append((i, pay[i+2], pay[i+5])); i += 6; continue
        i += 1
    return anchors, vks


def frame_index(anchors):
    """两侧独立 unwrap，合并成按 payload 位置排序的 (pos, abs_frame, side)。"""
    by_side = {}
    for (p, f, side) in anchors:
        by_side.setdefault(side, []).append((p, f))
    merged = []
    for side, lst in by_side.items():
        fr = _unwrap([f for _, f in lst])
        for (p, _f), u in zip(lst, fr):
            merged.append((p, u, side))
    merged.sort()
    return merged


def events(path):
    """主入口：返回 [(round_idx, frame, t_sec, code, name, state), ...]"""
    out = []
    for ri, (nf, pay) in enumerate(rounds(path)):
        anchors, vks = parse_round(pay)
        merged = frame_index(anchors)
        if not merged:
            continue
        pos = [m[0] for m in merged]; frm = [m[1] for m in merged]
        for (p, code, state) in vks:
            k = bisect.bisect_right(pos, p) - 1
            if k < 0:
                continue
            f = frm[k]
            out.append((ri, f, f / FPS, code, CODE_NAME.get(code, 'UNK_%02x' % code), state))
    return out


def press_events(path):
    """只要「按下」事件（过滤掉 _up 码与未定码）。"""
    keep = {'A','D','W','W_or_S','J_attack','U_skill1','I_skill2','O_skill3','K_scroll','L_summon'}
    return [e for e in events(path) if e[4] in keep]


def stats(path):
    import collections
    ev = events(path)
    c = collections.Counter(e[4] for e in ev)
    return {'n': len(ev), 'codes': dict(c.most_common())}


def _main():
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument('--file', required=True)
    ap.add_argument('--all', action='store_true', help='含语义未定码')
    ap.add_argument('--limit', type=int, default=40)
    a = ap.parse_args()
    ev = events(a.file) if a.all else press_events(a.file)
    print('%-6s %-7s %-9s %-16s %s' % ('round', 'frame', 't_sec', 'code', 'name'))
    for (ri, f, t, code, name, st) in ev[:a.limit]:
        print('%-6d %-7d %-9.2f 0x%02x            %s (st=%d)' % (ri, f, t, code, name, st))
    print('')
    s = stats(a.file)
    print('总计 %d 事件: %s' % (s['n'], s['codes']))


if __name__ == '__main__':
    _main()