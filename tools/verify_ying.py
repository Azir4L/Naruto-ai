# -*- coding: utf-8 -*-
"""逐层 + 主干端到端对拍：tflite 官方模型 vs tools/ying_torch.py 复原的 PyTorch 网络。

用法:
    py verify_ying.py            # 五档全查
    py verify_ying.py --model 影

判据:
    逐层：每层用 tflite 真实中间输入跑 F.linear，取 min(带ReLU, 不带ReLU)/max|y| < 1e-3
    端到端：用 tflite 真实的 l1 输入张量跑复原的 l1→l2→l3→四头，与 tflite 四输出比绝对误差 < 1e-2

★ 必须关掉 XNNPACK delegate，否则 experimental_preserve_all_tensors 读到第二份缓冲。
"""
import argparse
import os
import sys

import numpy as np
import torch
import torch.nn.functional as F
from ai_edge_litert.interpreter import Interpreter, OpResolverType

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ying_torch as Y

FC_P = "actionfight_ppo/global/network/dnn/"
# tflite 输出名后缀 → 我们 FC 层名
OUT_MAP = [("mask_action_fight", "logits_p_action_fight"),
           ("mask_action_lr", "logits_p_action_lr"),
           ("mask_action_ud", "logits_p_action_ud"),
           ("v", "logits_v")]

_FC_CACHE = {}


def fc_meta(it, key):
    """返回 FC 层名 → op 的映射。

    ★ 缓存必须按「模型名」而不是 id(it)：多个 Interpreter 会被 GC 复用 id，
      按 id 缓存会拿到上一档模型的层表，形状全错。
    """
    if key in _FC_CACHE:
        return _FC_CACHE[key]
    det = it.get_tensor_details()
    m = {}
    for o in it._get_ops_details():
        if o["op_name"] != "FULLY_CONNECTED":
            continue
        nm = det[int(o["inputs"][1])]["name"].replace(FC_P, "").replace("/MatMul", "")
        m[nm] = o
    _FC_CACHE[key] = m
    return m


def open_it(name):
    p = os.path.join(Y.NN_DIR, Y.MODELS[name])
    it = Interpreter(model_path=p, experimental_preserve_all_tensors=True,
                     experimental_op_resolver_type=OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES)
    it.allocate_tensors()
    return it


def feed(it, seed=7):
    rng = np.random.default_rng(seed)
    for d in it.get_input_details():
        if d["dtype"] == np.int32:
            v = np.ones(d["shape"], np.int32)
        else:
            v = rng.random(d["shape"]).astype(np.float32)
        it.set_tensor(d["index"], v)
    it.invoke()


def out_of(it, suffix):
    for d in it.get_output_details():
        k = d["name"]
        if k == suffix or k.endswith("/" + suffix):
            return it.get_tensor(d["index"]).astype(np.float32).ravel()
    raise KeyError(suffix)


def check_layers(name, verbose=False):
    it = open_it(name)
    feed(it)
    meta = fc_meta(it, name)
    worst, n, bad = 0.0, 0, []
    for nm, o in meta.items():
        x = it.get_tensor(int(o["inputs"][0])).astype(np.float32).reshape(1, -1)
        w = np.asarray(it.get_tensor(int(o["inputs"][1])), dtype=np.float32)
        b = np.asarray(it.get_tensor(int(o["inputs"][2])), dtype=np.float32)
        y = it.get_tensor(int(o["outputs"][0])).astype(np.float32).ravel()
        # 有些层 bias 是空张量（get_tensor 返回标量）→ 该层无偏置
        bt = torch.from_numpy(b) if b.ndim == 1 and b.size == w.shape[0] else None
        lin = F.linear(torch.from_numpy(x), torch.from_numpy(w), bt).numpy().ravel()
        mode, e = min((("relu", np.max(np.abs(np.maximum(lin, 0) - y))),
                       ("raw", np.max(np.abs(lin - y)))), key=lambda t: t[1])
        rel = float(e) / max(1e-6, float(np.max(np.abs(y))))
        worst = max(worst, rel)
        n += 1
        if rel > 1e-3:
            bad.append((nm, mode, rel))
    return n, worst, bad


def check_trunk(name):
    it = open_it(name)
    feed(it)
    meta = fc_meta(it, name)
    net = Y.load(name)
    L = dict(net.named_layers())
    if "l1" not in meta:
        return None
    x = it.get_tensor(int(meta["l1"]["inputs"][0])).astype(np.float32).reshape(1, -1)
    h = F.relu(L["l1"](torch.from_numpy(x)))
    h = F.relu(L["l2"](h))
    h = F.relu(L["l3"](h))
    worst = 0.0
    rows = []
    for suffix, fcn in OUT_MAP:
        ref = out_of(it, suffix)
        mine = L[fcn](h).detach().numpy().ravel()
        e = float(np.max(np.abs(mine - ref)))
        rows.append((suffix, e, int(np.argmax(ref)), int(np.argmax(mine))))
        worst = max(worst, e)
    return x.shape[1], worst, rows


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="", help="只查一档；默认五档全查")
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    names = [a.model] if a.model else ["下忍", "中忍", "上忍", "暗部", "影"]
    print("=" * 68)
    print("逐层对拍（相对误差，判据 < 1e-3）")
    print("=" * 68)
    ok_all = True
    for nm in names:
        n, rel, bad = check_layers(nm, a.verbose)
        flag = "OK" if rel < 1e-3 else "MISMATCH"
        ok_all = ok_all and rel < 1e-3
        print("  %-4s %2d 层  最大相对误差 %.2e  %s%s" %
              (nm, n, rel, flag, "" if not bad else "  " + str(bad[:2])))
    print()
    print("=" * 68)
    print("主干端到端（tflite 真实 l1 输入 → 复原 l1/l2/l3/四头，判据 < 1e-2）")
    print("=" * 68)
    for nm in names:
        r = check_trunk(nm)
        if r is None:
            print("  %-4s 无主干（该档无 l1）" % nm)
            continue
        dim, worst, rows = r
        flag = "OK" if worst < 1e-2 else "MISMATCH"
        ok_all = ok_all and worst < 1e-2
        print("  %-4s l1 输入 %4d 维  最大绝对误差 %.3e  %s" % (nm, dim, worst, flag))
        for suffix, e, ra, rb in rows:
            mark = "" if ra == rb else "  ← argmax 不同 %d vs %d" % (ra, rb)
            print("        %-18s err %.2e  tflite argmax %2d  torch argmax %2d%s" %
                  (suffix, e, ra, rb, mark))
    print()
    print("结论:", "全部一致，权重与结构可放心复用" if ok_all else "存在偏差，见上")
    return 0 if ok_all else 1


if __name__ == "__main__":
    sys.exit(main())
