# -*- coding: utf-8 -*-
"""tfl_scan.py —— 读 .tflite 的算子/张量表，输出输入输出形状与算子清单。

不依赖 tensorflow：直接解析 flatbuffer 的 TFLite schema（张量表在 file_identifier TFL3 之后）。
为稳妥，这里用「扫描 strings + 解析 buffer 里的 name 字段顺序」的近似法，
并结合对 flatbuffer 的通用遍历取 shape。

用法：py -u prog/tfl_scan.py ..\.cap\nt\small.tflite
"""
import sys, struct, re


def read_u32(b, off):
    return struct.unpack_from("<I", b, off)[0]


def find_tfl3(b):
    return b.find(b"TFL3")


def tensor_shapes(b):
    """在 flatbuffer 里找 Tensor 表的 shape（vector<int32>）。
    近似法：扫所有 4 字节小端，找 (len<=6, 随后 len 个 <=4096 的 int32) 且紧跟 dilation/quant 特征。
    更可靠的做法是走完整 schema；这里先用「名字附近的 shape」启发式。
    """
    out = []
    # 收集所有 "..." name 字符串及其位置
    names = [(m.start(), m.group().decode("latin1"))
             for m in re.finditer(rb"[\x20-\x7e]{3,80}", b)]
    return names


def ops_used(b):
    """TFLite 的 opcode 名以 builtin code 存在 opcode table；
    这里退化为统计常见算子名字串出现次数（MLIR 会留 op 名）。"""
    pats = [b"CONV_2D", b"FULLY_CONNECTED", b"RESHAPE", b"CONCATENATION",
            b"MAX_POOL_2D", b"SOFTMAX", b"ADD", b"MUL", b"LOG", b"MAXIMUM",
            b"RELU", b"CAST", b"SPLIT", b"STRIDED_SLICE", b"PAD"]
    return {p.decode(): b.count(p) for p in pats if b.count(p)}


def main():
    path = sys.argv[1] if len(sys.argv) > 1 else "../.cap/nt/small.tflite"
    b = open(path, "rb").read()
    print("[file] %s  %d B  TFL3@%d" % (path, len(b), find_tfl3(b)))
    print("[ops] %s" % ops_used(b))

    # 张量名：TFLite 里 Tensor.name 是字符串，紧邻其后是 buffer index / shape
    # 这里把含典型层名的字符串全列出来（已按 MLIR 归一化，同一个 MatMul+BiasAdd+Relu 会合名）
    names = tensor_shapes(b)
    key = [n for (o, n) in names if ("/" in n and ("MatMul" in n or "Conv" in n or
                                                  "concat" in n or "split" in n or
                                                  "MaxPool" in n or "Reshape" in n))]
    seen = set()
    print("\n=== 关键层名（去重，按出现顺序）===")
    for n in key:
        if n not in seen:
            seen.add(n)
            print("  ", n)

    # 输入/输出端：以 service_ / Placeholder / serving_default 等标记
    io = [n for (o, n) in names if re.search(r"(serving|Placeholder|input|output|state|action|mask)",
                                             n, re.I) and len(n) < 90]
    print("\n=== 疑似 IO 名（去重前 40）===")
    seen2 = set()
    k = 0
    for n in io:
        if n in seen2:
            continue
        seen2.add(n)
        print("  ", n)
        k += 1
        if k >= 40:
            break


if __name__ == "__main__":
    main()
