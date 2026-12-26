#!/usr/bin/env python
"""tfinspect.py —— 解析游戏内置 .tflite AI 模型的输入输出签名。

用法：
    py tfinspect.py models/nn/pata_ai_ying_model.tflite
    py tfinspect.py models/nn/*.tflite        # 全部
"""
import sys
import glob

import tflite
import flatbuffers


BUILTIN = {
    0: "FLOAT32", 1: "FLOAT16", 2: "INT32", 3: "UINT8", 4: "INT64",
    5: "STRING", 6: "BOOL", 7: "INT16", 9: "INT8", 10: "FLOAT64",
    11: "UINT64", 12: "UINT32", 13: "UINT16", 14: "COMPLEX64",
}


def tensor_shape(t):
    try:
        return [int(x) for x in t.ShapeAsNumpy()]
    except Exception:
        return []


def tensor_name(t):
    n = t.Name()
    return n.decode("utf-8", "replace") if n else ""


def dtype_name(t):
    return BUILTIN.get(t.Type(), "T%d" % t.Type())


def describe(path):
    buf = open(path, "rb").read()
    model = tflite.Model.GetRootAsModel(buf, 0)
    print("=" * 78)
    print("file      : %s  (%.2f MB)" % (path, len(buf) / 1048576.0))
    print("version   : %d" % model.Version())
    sg_n = model.SubgraphsLength()
    print("subgraphs : %d" % sg_n)

    # 找 SignatureDef
    sig_n = model.SignatureDefsLength() if hasattr(model, "SignatureDefsLength") else 0
    print("signatures: %d" % sig_n)
    sigs = {}
    for i in range(sig_n):
        sd = model.SignatureDefs(i)
        key = sd.SignatureKey()
        key = key.decode("utf-8", "replace") if key else ""
        ins, outs = {}, {}
        for j in range(sd.InputsLength()):
            ti = sd.Inputs(j)
            ins[ti.Name().decode() if ti.Name() else str(j)] = ti.TensorIndex()
        for j in range(sd.OutputsLength()):
            to = sd.Outputs(j)
            outs[to.Name().decode() if to.Name() else str(j)] = to.TensorIndex()
        sigs[key] = (ins, outs)
        print("  sig[%d] key=%r  inputs=%s  outputs=%s"
              % (i, key, list(ins.keys()), list(outs.keys())))

    sg = model.Subgraphs(0)
    nt = sg.TensorsLength()
    nops = sg.OperatorsLength()
    print("subgraph0 : tensors=%d  operators=%d" % (nt, nops))

    # 若有签名，用它标出输入输出；否则用 subgraph 的 Inputs/Outputs
    in_idx, out_idx = set(), set()
    for key, (ins, outs) in sigs.items():
        for v in ins.values():
            in_idx.add(v)
        for v in outs.values():
            out_idx.add(v)
    if not in_idx:
        for i in range(sg.InputsLength()):
            in_idx.add(sg.Inputs(i))
        for i in range(sg.OutputsLength()):
            out_idx.add(sg.Outputs(i))

    def show(tag, idxs):
        for i in sorted(idxs):
            if i < 0 or i >= nt:
                continue
            t = sg.Tensors(i)
            print("  %-6s [%3d] %-48s %-8s %s"
                  % (tag, i, tensor_name(t)[:48], dtype_name(t), tensor_shape(t)))

    print("  --- INPUTS ---")
    show("IN", in_idx)
    print("  --- OUTPUTS ---")
    show("OUT", out_idx)

    # 统计算子类型（前 12 个高频）
    from collections import Counter
    c = Counter()
    for i in range(min(nops, 5000)):
        op = sg.Operators(i)
        code = op.OpcodeIndex()
        oc = model.OperatorCodes(code)
        b = oc.BuiltinCode()
        c[b] += 1
    print("  --- OP CODES (top) ---")
    print("   ", dict(c.most_common(12)))

    # 量化参数（第一条输入若为 uint8/int8，常带 scale/zero_point）
    for i in sorted(in_idx)[:3]:
        t = sg.Tensors(i)
        q = t.Quantization()
        if q and q.ScaleLength():
            sc = [q.Scale(k) for k in range(min(4, q.ScaleLength()))]
            zp = [q.ZeroPoint(k) for k in range(min(4, q.ZeroPointLength()))]
            print("  quant[%d] scale=%s zero_point=%s" % (i, sc, zp))


def main():
    args = sys.argv[1:]
    if not args:
        args = sorted(glob.glob("models/nn/*.tflite"))
    for p in args:
        try:
            describe(p)
        except Exception as e:
            print("!! %s: %s" % (p, e))


if __name__ == "__main__":
    main()
