#!/usr/bin/env python
"""nn_probe.py —— 研究游戏内置 AI 模型（影/暗部/上忍/中忍/下忍）。

三件事：
  1. 打印完整网络结构（每层算子、输入输出张量形状），看是 MLP 还是带 RNN；
  2. 对 state_normalized 的 1008 维做「逐维敏感度扫描」——每次只把一个维度置 1，
     看 3 个动作头的输出变化，反推哪些维度重要、能否按块分组；
  3. 输出每个维度的敏感度排行，帮助猜测语义（血量/CD/坐标/距离…）。

用法：
    py nn_probe.py --arch              # 只看结构
    py nn_probe.py --sense             # 逐维敏感度（约 1008 次推理，1~3 秒）
    py nn_probe.py --sense --model anbu
"""
import os
import sys
import argparse

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
MODELS = os.path.join(HERE, "..", "models", "nn")

INT_INPUTS = {
    "char_ids": [1, 2], "item_ids": [1, 2], "psy_ids": [1, 2],
    "skill_ids": [1, 6], "skill_names": [1, 30], "element_ids": [1, 120],
    "hit_skill_ids": [1, 60],
    "action_mask_ud": [1, 3], "action_mask_lr": [1, 3], "action_mask_fight": [1, 21],
}
FLOAT_INPUTS = {
    "scene_normalized": [1, 3],
    "state_normalized": [1, 1008],
    "element_normals": [1, 2280],
}


def make_interp(name):
    from ai_edge_litert.interpreter import Interpreter
    p = os.path.join(MODELS, "pata_ai_%s_model.tflite" % name)
    it = Interpreter(model_path=p)
    it.allocate_tensors()
    return it


def feed(it, state=None, masks_all=True):
    """喂一组输入；state 为 1008 维向量（None=全 0）。"""
    ins = it.get_input_details()
    d = {}
    for x in ins:
        nm = x["name"]
        if nm in FLOAT_INPUTS:
            d[nm] = np.zeros(x["shape"], dtype=x["dtype"])
        else:
            d[nm] = np.zeros(x["shape"], dtype=x["dtype"])
    if masks_all:
        d["action_mask_ud"][:] = 1
        d["action_mask_lr"][:] = 1
        d["action_mask_fight"][:] = 1
    if state is not None:
        d["state_normalized"][0, :len(state)] = state
    for nm, v in d.items():
        for x in ins:
            if x["name"] == nm:
                it.set_tensor(x["index"], v)
    return d


def out_heads(it):
    outs = it.get_output_details()
    res = {}
    for x in outs:
        nm = x["name"].split("/")[-1]
        res[nm] = it.get_tensor(x["index"]).astype(np.float64).copy()
    return res


def arch(name):
    it = make_interp(name)
    ins = it.get_input_details()
    outs = it.get_output_details()
    print("=" * 78)
    print("model %s" % name)
    print("-- inputs --")
    for x in ins:
        print("   %-22s %-8s %s" % (x["name"], np.dtype(x["dtype"]).name, list(x["shape"])))
    print("-- outputs --")
    for x in outs:
        nm = x["name"].split("/")[-1]
        print("   %-22s %-8s %s" % (nm, np.dtype(x["dtype"]).name, list(x["shape"])))

    # 遍历算子，打印非平凡层
    det = it._get_ops_details() if hasattr(it, "_get_ops_details") else []
    print("-- ops (%d) --" % len(det))
    seen = {}
    for i, op in enumerate(det):
        nm = op.get("op_name", "?")
        seen[nm] = seen.get(nm, 0) + 1
    print("   ", seen)
    # 关键：找出所有 DENSE / FULLY_CONNECTED / LSTM 层的形状
    tt = it.get_tensor_details()
    dense_like = []
    for x in tt:
        sh = list(x["shape"])
        if x["name"] and ("MatMul" in x["name"] or "dense" in x["name"].lower()
                          or "kernel" in x["name"].lower() or "weight" in x["name"].lower()):
            dense_like.append((x["name"], sh, x["quantization"]))
    print("-- weight-like tensors (%d) --" % len(dense_like))
    for nm, sh, q in dense_like[:30]:
        print("   %-56s %s" % (nm[:56], sh))


def sense(name, top=40):
    it = make_interp(name)
    base = feed(it, state=None)
    it.invoke()
    b = out_heads(it)
    b_ud = b["mask_action_ud"][0]
    b_lr = b["mask_action_lr"][0]
    b_fi = b["mask_action_fight"][0]
    b_v = float(b["v"][0])

    N = 1008
    sens = np.zeros(N)
    argmax_fight = np.zeros(N, dtype=int)
    for i in range(N):
        s = np.zeros(N, dtype=np.float32)
        s[i] = 1.0
        feed(it, state=s)
        it.invoke()
        o = out_heads(it)
        d = (np.abs(o["mask_action_ud"][0] - b_ud).sum()
             + np.abs(o["mask_action_lr"][0] - b_lr).sum()
             + np.abs(o["mask_action_fight"][0] - b_fi).sum())
        sens[i] = d
        argmax_fight[i] = int(np.argmax(o["mask_action_fight"][0]))

    print("=" * 78)
    print("model %s   state_normalized 逐维敏感度（置 1 时输出 L1 变化）" % name)
    print("baseline v=%.3f  fight_argmax=%d" % (b_v, int(np.argmax(b_fi))))
    print("敏感度: max=%.3f  mean=%.3f  nonzero=%d/%d"
          % (sens.max(), sens.mean(), int((sens > 1e-6).sum()), N))
    order = np.argsort(-sens)[:top]
    print("-- top %d 维度 --" % top)
    for i in order:
        if sens[i] < 1e-6:
            break
        print("   dim %4d  sens %8.3f   fight_argmax -> %d" % (i, sens[i], argmax_fight[i]))
    print("-- 分块均值（每 16 维一块，共 %d 块）--" % (N // 16))
    blocks = sens.reshape(N // 16, 16).mean(axis=1)
    for i, v in enumerate(blocks):
        bar = "#" * int(min(60, v * 4))
        print("   block %3d [%4d-%4d] %8.3f  %s"
              % (i, i * 16, i * 16 + 15, v, bar))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="ying")
    ap.add_argument("--arch", action="store_true")
    ap.add_argument("--sense", action="store_true")
    ap.add_argument("--top", type=int, default=40)
    a = ap.parse_args()
    if a.arch or not a.sense:
        arch(a.model)
    if a.sense:
        sense(a.model, a.top)


if __name__ == "__main__":
    main()
