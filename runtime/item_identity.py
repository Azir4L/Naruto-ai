# -*- coding: utf-8 -*-
"""item_identity.py - 秘卷/通灵身份与效果特征块（离线/在线共用）。

块结构：scroll_struct(6) + summon_struct(12) + scroll_onehot(self) + summon_onehot(self)。
词表只从训练样本中出现的真实家族键构建，缺失/0 落 UNK 槽（最后一个位置）。
向后兼容：旧数据集/旧模型没有 extra_dim，不调用本模块。
"""
import os, sys
import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import obs_scroll as OS
import obs_summon as OM

SCROLL_FEAT_DIM = OS.SCROLL_DIM      # 6 (3 per side)
SUMMON_FEAT_DIM = OM.SUMMON_DIM      # 12 (6 per side)
STRUCT_DIM = SCROLL_FEAT_DIM + SUMMON_FEAT_DIM

def family(sid):
    if sid is None:
        return None
    try:
        n = int(sid)
    except Exception:
        return None
    if n <= 0:
        return None
    s = str(n)
    return s[:5] if len(s) >= 5 else s

def sids_of(row, key):
    v = (row or {}).get(key)
    if isinstance(v, (list, tuple)) and len(v) >= 2:
        out = []
        for x in v[:2]:
            try:
                out.append(int(x or 0))
            except Exception:
                out.append(0)
        return out
    return [0, 0]

def scroll_feat(sids):
    sids = sids or [0, 0]
    vs, _ = OS._side(sids[0] if len(sids) > 0 else 0)
    vo, _ = OS._side(sids[1] if len(sids) > 1 else 0)
    return np.asarray(vs + vo, dtype=np.float32)

def summon_feat(sids):
    sids = sids or [0, 0]
    vs, _ = OM._side(sids[0] if len(sids) > 0 else 0)
    vo, _ = OM._side(sids[1] if len(sids) > 1 else 0)
    return np.asarray(vs + vo, dtype=np.float32)

def build_vocab(sids_list):
    vs = set()
    for sids in sids_list:
        pair = sids or [0, 0]
        f = family(pair[0] if len(pair) > 0 else 0)
        if f:
            vs.add(f)
    return sorted(vs)

def feat_dim(scroll_vocab, summon_vocab):
    return SCROLL_FEAT_DIM + SUMMON_FEAT_DIM + (len(scroll_vocab) + 1) + (len(summon_vocab) + 1)

def encode(fam, vocab):
    v = np.zeros(len(vocab) + 1, dtype=np.float32)
    if fam and fam in vocab:
        v[vocab.index(fam)] = 1.0
    else:
        v[-1] = 1.0
    return v

def block_from_sids(scroll_sids, summon_sids, scroll_vocab, summon_vocab):
    sf = scroll_feat(scroll_sids)
    mf = summon_feat(summon_sids)
    se = encode(family((scroll_sids or [0, 0])[0]), scroll_vocab)
    me = encode(family((summon_sids or [0, 0])[0]), summon_vocab)
    return np.concatenate([sf, mf, se, me]).astype(np.float32)

def block_of_row(row, scroll_vocab, summon_vocab):
    return block_from_sids(sids_of(row, 'scroll_sid'), sids_of(row, 'summon_sid'), scroll_vocab, summon_vocab)