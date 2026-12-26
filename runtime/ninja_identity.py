# -*- coding: utf-8 -*-
"""真实忍者 resID 身份特征（观测扩展的单一实现）。

离线 live_to_npz.py 与在线 ai_worker.py 共用本模块，保证口径一致：
  · 只把真实 resID 放进词表；旧语料的 fp:xxx 指纹、None、unknown 一律进入最后一列 UNK。
  · 特征是一热向量，长度 = len(vocab) + 1（最后一维是 UNK）。
  · 词表来自训练集本身（npz 的 ninja_vocab），模型 meta 里保存同一份词表；
    运行期遇到新 resID 自动落入 UNK，不会报错。
"""
import numpy as np

UNK_ID = "<UNK>"


def is_real_resid(x):
    """真实 resID 才可作为身份；旧 CD 指纹 / 空值返回 False。"""
    if x is None:
        return False
    s = str(x).strip()
    if not s or s == "unknown" or s.lower().startswith("fp:"):
        return False
    return True


def build_vocab(ids):
    """从训练集的我方忍者 resID 构造排序后的词表（不含 UNK 槽）。"""
    return sorted({str(x).strip() for x in ids if is_real_resid(x)})


def feat_dim(vocab):
    return len(vocab) + 1


def encode(nid, vocab):
    """把单个 resID 编成 len(vocab)+1 维一热向量；未知/旧指纹落 UNK 槽。"""
    vocab = list(vocab or [])
    v = np.zeros(len(vocab) + 1, dtype=np.float32)
    s = "" if nid is None else str(nid).strip()
    try:
        j = vocab.index(s)
    except ValueError:
        j = len(vocab)
    v[j] = 1.0
    return v


def self_id_from_row(row):
    """从实时/离线一拍里取我方 resID。兼容 ninja=[self,opp]、ninja={self:...}。"""
    if not isinstance(row, dict):
        return None
    x = row.get("ninja")
    if isinstance(x, dict):
        return x.get("self")
    if isinstance(x, (list, tuple)):
        return x[0] if len(x) > 0 else None
    if isinstance(x, str):
        return x
    return row.get("resid")


def encode_self_from_row(row, vocab):
    return encode(self_id_from_row(row), vocab)
