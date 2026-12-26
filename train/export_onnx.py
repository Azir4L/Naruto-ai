#!/usr/bin/env python
"""
export_onnx.py —— PyTorch 检查点 → ONNX（给设备侧 onnxruntime 用）

  py export_onnx.py --ckpt ckpt/bc.pt --out models/bc.onnx
  py export_onnx.py --ckpt ckpt/bc.pt --out models/bc.onnx --verify

导出后的模型输入：
  img  float32 [N, 3, 90, 160]   已归一化到 0..1
  num  float32 [N, 32]           已按 num_mean/num_std 标准化
输出：
  policy [N, 15]   动作 logits（设备侧 argmax 或 softmax 采样）
  value  [N]       价值
  aux    [N, 6]    辅助回归

验证会跑 onnxruntime 与 PyTorch 对比，输出最大绝对误差。
"""
import argparse
import os

import numpy as np
import torch

from model import NrtPolicy


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ckpt", default="ckpt/bc.pt")
    ap.add_argument("--out", default="models/bc.onnx")
    ap.add_argument("--width", type=int, default=None)
    ap.add_argument("--opset", type=int, default=17)
    ap.add_argument("--verify", action="store_true")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(args.out) or ".", exist_ok=True)

    # ckpt 是自己训练刚生成的本地文件，里面除了 state_dict 还存了
    # num_mean/num_std（numpy 数组）。torch 2.6+ 的 weights_only=True 默认
    # 会拦 numpy global，这里走 weights_only=False —— 只读自己产出的 ckpt。
    sd = torch.load(args.ckpt, map_location="cpu", weights_only=False)
    state = sd["model"] if "model" in sd else sd
    width = args.width or sd.get("width", 32)
    num_mean = sd.get("num_mean")
    num_std = sd.get("num_std")

    model = NrtPolicy(width=width)
    model.load_state_dict(state)
    model.eval()

    dummy_img = torch.zeros(1, 3, 90, 160)
    dummy_num = torch.zeros(1, 32)

    torch.onnx.export(
        model,
        (dummy_img, dummy_num),
        args.out,
        input_names=["img", "num"],
        output_names=["policy", "value", "aux"],
        dynamic_axes={"img": {0: "batch"}, "num": {0: "batch"},
                      "policy": {0: "batch"}, "value": {0: "batch"},
                      "aux": {0: "batch"}},
        opset_version=args.opset,
        do_constant_folding=True,
        # torch 2.9+ 默认走 dynamo 导出器，它依赖 onnxscript（本机没装）。
        # 我们的模型只有 Conv/BN/ReLU/Linear/GlobalAvgPool，TorchScript
        # 导出器完全够用，而且产出的图更小更稳。
        dynamo=False,
    )
    size = os.path.getsize(args.out)
    print(f"exported {args.out}  ({size/1024:.0f} KB)  opset={args.opset}  width={width}")

    if num_mean is not None:
        np.save(os.path.join(os.path.dirname(args.out) or ".", "num_mean.npy"), num_mean)
        np.save(os.path.join(os.path.dirname(args.out) or ".", "num_std.npy"), num_std)
        print("saved num_mean.npy / num_std.npy")

    if args.verify:
        import onnxruntime as ort
        sess = ort.InferenceSession(args.out, providers=["CPUExecutionProvider"])
        rng = np.random.default_rng(0)
        img = rng.random((4, 3, 90, 160), dtype=np.float32)
        num = rng.standard_normal((4, 32)).astype(np.float32)

        with torch.no_grad():
            tp, tv, ta = model(torch.from_numpy(img), torch.from_numpy(num))
        op, ov, oa = sess.run(None, {"img": img, "num": num})

        for name, a, b in (("policy", tp.numpy(), op), ("value", tv.numpy(), ov),
                           ("aux", ta.numpy(), oa)):
            err = float(np.abs(a - b).max())
            print(f"  {name:7s} max_abs_err={err:.3e}  shape={b.shape}")
        print("onnxruntime:", ort.__version__)


if __name__ == "__main__":
    main()
