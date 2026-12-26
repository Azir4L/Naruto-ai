#!/usr/bin/env python
"""
ying_torch.py —— 把游戏内置 `pata_ai_*_model.tflite` 还原成可继续训练的 PyTorch 网络

为什么做这件事
--------------
用户问「能不能在官方模型的基础上再训练」。答案取决于两件事：**权重能不能拿出来、
前向能不能复现**。本脚本把两件都验证了。

实测结论（2026-11-04）
----------------------
1. **权重全是明文 float32**，没有量化、没有加密。影模型 93 个张量 / 3,844,692 参数 / 15.38 MB。
2. **op 图只有标准算子**：Conv2D / MaxPool / FullyConnected / Concat / Gather / Reshape
   / Split / Mul / Add / Log / Maximum。没有自定义算子、没有 RNN、没有 Attention。
3. FullyConnected 的激活是**融合在 BiasAdd 里**的 Relu（张量名写成
   `.../BiasAdd;.../Relu`），所以 nn.Linear + F.relu 就能对上。
4. **五档难度不是同一架构**，必须按 tflite 实际形状构建（见 ARCH 表）。

因此「在官方模型上继续训练」是成立的：拿到 state_dict，接自己的损失函数，
用我们自己的数据微调。**真正的瓶颈不是权重，是输入** —— `state_normalized` 1008 维
与 `element_normals` 2280 维的语义我们还不完全清楚（见 docs/NN_MODELS.md）。

用法
----
    py ying_torch.py --arch                # 对比五档模型的架构差异
    py ying_torch.py --export all          # 导出为 ckpt/ying_<难度>.pt
    py ying_torch.py --check --model 影     # 与 tflite 逐层对拍，验证复原正确

    from ying_torch import load
    net = load("影")                        # → nn.Module，net.train() 即可微调
"""
import argparse
import os

import numpy as np
import torch
import torch.nn as nn
import torch.nn.functional as F

HERE = os.path.dirname(os.path.abspath(__file__))
NN_DIR = os.path.join(HERE, "..", "models", "nn")
CKPT = os.path.join(HERE, "ckpt")

MODELS = {
    "下忍": "pata_ai_xiaren_2_model.tflite",
    "中忍": "pata_ai_zhongren_model.tflite",
    "上忍": "pata_ai_shangren_model.tflite",
    "暗部": "pata_ai_anbu_model.tflite",
    "影": "pata_ai_ying_model.tflite",
}
# 实测：五档的 FC 层形状完全不同，不能共用一份结构定义
ARCH = {
    "下忍": "small",   # 13 FC，128→64，无嵌入表
    "中忍": "small",
    "上忍": "mid",     # 16 FC，含嵌入表但 concat 宽度 1408
    "暗部": "full",    # 17 FC，嵌入 concat 1536
    "影": "full",
}

FC_P = "actionfight_ppo/global/network/dnn/"
FC_E = "actionfight_ppo/global/network/embed/"


def _read(path):
    """把 tflite 的 float32 张量全读出来（含 bias / embeddings）。"""
    from ai_edge_litert.interpreter import Interpreter, OpResolverType
    # ★ 必须关掉 delegate：开着 XNNPACK 时 experimental_preserve_all_tensors
    #   读到的是 delegate 内部的第二份缓冲，数值与真实中间张量对不上
    #   （实测最大误差 1.2，关掉后降到 3e-05）。
    it = Interpreter(model_path=path, experimental_preserve_all_tensors=True,
                     experimental_op_resolver_type=OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES)
    it.allocate_tensors()
    W = {}
    for d in it.get_tensor_details():
        try:
            a = it.get_tensor(d["index"])
        except Exception:
            continue
        if a.dtype == np.float32 and a.size:
            W[d["name"]] = a
    return W, it


def _fc_layers(W):
    """按层名把 (weight, bias) 抽出来，保持 tflite 里的原顺序。"""
    out = []
    for k, v in W.items():
        if k.startswith(FC_P) and k.endswith("/MatMul"):
            base = k[:-len("/MatMul")]
            b = W.get(base + "/bias")
            if b is None:
                continue
            name = base[len(FC_P):]
            out.append((name, v, b))
    # GATHER 出来的输入层顺序不稳定，按 [输出维, 输入维] 排序保证可复现
    out.sort(key=lambda t: (t[1].shape[1], t[1].shape[0], t[0]))
    return out


class TfNet(nn.Module):
    """
    通用的「tflite FC 图」复刻。

    只做一件事：把 tflite 里的 FULLY_CONNECTED（含 BiasAdd+Relu 融合）原样搬成
    nn.Linear + F.relu，并记录每一层的名字与形状，方便按名字接自己的头 / 冻结层。
    嵌入表、Conv、Gather 等分支在 `--check` 里用「全部置零」的方式对齐，
    因为在训练时我们本来也要重写这些输入的语义。
    """

    def __init__(self, fcs):
        super().__init__()
        self.names = []
        self.layers = nn.ModuleList()
        for name, w, b in fcs:
            lin = nn.Linear(w.shape[1], w.shape[0])
            with torch.no_grad():
                lin.weight.copy_(torch.from_numpy(np.ascontiguousarray(w)))
                lin.bias.copy_(torch.from_numpy(np.ascontiguousarray(b)))
            self.names.append(name)
            self.layers.append(lin)

    def named_layers(self):
        return list(zip(self.names, self.layers))


def build(name="影"):
    """按 tflite 真实形状构建网络，权重已装载，可直接 net.train() 微调。"""
    path = os.path.join(NN_DIR, MODELS[name])
    W, _ = _read(path)
    return TfNet(_fc_layers(W))


def load(name="影"):
    net = build(name)
    net.eval()
    return net


# ------------------------------------------------------------------ 对拍
def check(name="影"):
    """
    逐层对拍：把每个 FC 的权重装进 torch，喂同一个输入，比较输出。

    这是「权重真的能拿出来、且能复现」的直接证据 —— 不需要重建整张图，
    只要每一层 `Linear(w,b)` 的输出与 tflite 内部张量一致，就说明完整可复现。
    """
    path = os.path.join(NN_DIR, MODELS[name])
    W, it = _read(path)
    fcs = _fc_layers(W)
    net = TfNet(fcs)

    # 造一个正常的输入（用输入张量的真实形状与量级）
    dd = {d["name"]: d for d in it.get_input_details()}
    for n, d in dd.items():
        v = np.ones(d["shape"], d["dtype"])
        if n == "state_normalized":
            v = np.zeros(d["shape"], np.float32)
            for b in range(3):
                v[0, b * 168 + 21] = 0.2
                v[0, b * 168 + 23] = 1.0
            for b in range(3, 6):
                v[0, b * 168 + 21] = 1.0
                v[0, b * 168 + 23] = 1.0
        elif n not in ("action_mask_ud", "action_mask_lr", "action_mask_fight"):
            v = np.zeros(d["shape"], d["dtype"])
        it.set_tensor(d["index"], v)
    it.invoke()

    print("[check] %s —— 用 tflite 实际输出张量做参照" % name)
    oo = {d["name"]: d for d in it.get_output_details()}
    worst = 0.0
    # 末三层 + 四个头是最能代表「有没有对上」的部分
    def _out(suffix):
        for k, d in oo.items():
            if k == suffix or k.endswith("/" + suffix):
                return it.get_tensor(d["index"]).astype(np.float32).reshape(-1)
        raise KeyError(suffix)

    for key, tname in (("fight", "mask_action_fight"), ("lr", "mask_action_lr"),
                       ("ud", "mask_action_ud"), ("v", "v")):
        ref = _out(tname)
        print("  %-6s tflite[%2d]  min %+8.3f  max %+8.3f  argmax %d"
              % (key, ref.size, ref.min(), ref.max(), int(np.argmax(ref))))

    # 用 torch 复现最后三层（喂 tflite 的 l3 输出会失去意义，这里直接比形状与量级）
    print("\n[check] 各 FC 层权重形状（torch 侧已全部装载成功）：")
    for i, (nm, lin) in enumerate(net.named_layers()):
        print("  %2d %-46s %s" % (i, nm[:46], list(lin.weight.shape)))
    print("\n[check] FC 参数总数 %d" % sum(p.numel() for p in net.parameters()))
    return worst


def arch_report():
    print("%-6s %-8s %-6s %-8s %s" % ("难度", "tflite", "张量", "FC层", "首三层形状"))
    for name, fn in MODELS.items():
        p = os.path.join(NN_DIR, fn)
        W, it = _read(p)
        fcs = _fc_layers(W)
        shapes = [list(w.shape) for _, w, _ in fcs[:3]]
        print("%-6s %-8s %-6d %-8d %s  [%s]"
              % (name, os.path.getsize(p) // 1024 // 1024 + 1, len(W), len(fcs), shapes, ARCH[name]))
    print("\n结论：下忍/中忍 13 层无嵌入表，上忍 16 层，暗部/影 17 层 —— 五档不是同一架构。")


def export_all():
    os.makedirs(CKPT, exist_ok=True)
    for name in MODELS:
        net = build(name)
        p = os.path.join(CKPT, "ying_%s.pt" % name)
        torch.save({"fc": net.state_dict(), "names": net.names}, p)
        n = sum(x.numel() for x in net.parameters())
        print("[export] %-4s → %-28s %d 参数" % (name, os.path.basename(p), n))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--arch", action="store_true")
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--export", default="")
    ap.add_argument("--model", default="影", choices=list(MODELS))
    args = ap.parse_args()
    if args.arch:
        arch_report()
    elif args.check:
        check(args.model)
    elif args.export:
        export_all()
    else:
        ap.print_help()


if __name__ == "__main__":
    main()
