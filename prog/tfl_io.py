# -*- coding: utf-8 -*-
"""tfl_io.py —— 用 flatbuffers 的 tflite schema 读模型输入输出形状与全部张量名。

用法：py -u prog/tfl_io.py ..\.cap\nt\small.tflite
"""
import sys
from tflite.Model import Model

BUILTIN = {}


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "../.cap/nt/small.tflite"
    buf = open(path, "rb").read()
    m = Model.GetRootAsModel(buf, 0)
    print("[model] %s  %d B  version=%d" % (path, len(buf), m.Version()))
    print("[desc]", (m.Description() or b"").decode("latin1"))
    print("[subgraphs]", m.SubgraphsLength())
    sg = m.Subgraphs(0)
    tensors = sg.TensorsLength()
    print("[tensors]", tensors, " operators", sg.OperatorsLength())

    def tname(i):
        t = sg.Tensors(i)
        n = t.Name()
        return n.decode("latin1") if n else ""

    def tshape(i):
        t = sg.Tensors(i)
        return [t.Shape(j) for j in range(t.ShapeLength())]

    print("\n=== 输入 ===")
    for j in range(sg.InputsLength()):
        i = sg.Inputs(j)
        print("  #%d %-60s %s" % (i, tname(i), tshape(i)))
    print("\n=== 输出 ===")
    for j in range(sg.OutputsLength()):
        i = sg.Outputs(j)
        print("  #%d %-60s %s" % (i, tname(i), tshape(i)))

    print("\n=== 含 state/logits/mask 的张量 ===")
    import re
    pat = re.compile(r"(state|logits|mask|input|action)", re.I)
    for i in range(tensors):
        n = tname(i)
        if n and pat.search(n):
            print("  #%-4d %-70s %s" % (i, n, tshape(i)))

    print("\n=== opcode 使用统计 ===")
    from collections import Counter
    c = Counter()
    for k in range(sg.OperatorsLength()):
        op = sg.Operators(k)
        oc = m.OperatorCodes(op.OpcodeIndex())
        code = oc.BuiltinCode()
        c[code] += 1
    names = {0: "ADD", 3: "CONV_2D", 4: "DEPTHWISE_CONV_2D", 9: "FULLY_CONNECTED",
             17: "MAX_POOL_2D", 22: "RESHAPE", 25: "SOFTMAX", 2: "CONCATENATION",
             6: "DIV", 18: "MUL", 20: "PAD", 42: "SPLIT", 43: "SPLIT_V",
             48: "STRIDED_SLICE", 80: "LOG", 55: "MAXIMUM", 53: "MINIMUM",
             83: "CAST", 114: "QUANTIZE", 19: "NEG", 84: "SUB", 1: "AVERAGE_POOL_2D"}
    for k, v in c.most_common():
        print("  %-4d %-22s x%d" % (k, names.get(k, "?"), v))


if __name__ == "__main__":
    main()
