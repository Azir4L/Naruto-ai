"""判档取证：本地五档文件里各独占串的真实出现次数。

用途 = 证明内存里「影 0 / 暗部 7」不是扫描漏了，而是文件层面确实如此：
若某串在本地 ying 文件里出现 N 次、在内存里 0 次，而 anbu 串全中，
那加载的就是 anbu。反之亦然。
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
NN = os.path.join(HERE, "..", "models", "nn")
TIERS = ["xiaren_2", "zhongren", "shangren", "anbu", "ying"]

MARKERS = [
    "actionfight_ppo/global/network/ExpandDims1",
    "actionfight_ppo/global/network/FloorMod",
    "actionfight_ppo/global/network/add/y",
    "actionfight_ppo/global/network/Any",
    "actionfight_ppo/global/network/Const",
    "actionfight_ppo/global/network/Select_1",
    "actionfight_ppo/global/network/Greater",
    "actionfight_ppo/global/network/concat_1",
    "actionfight_ppo/global/network/Equal_1",
    "actionfight_ppo/global/network/strided_slice",
]


def main():
    bufs = {}
    for t in TIERS:
        p = os.path.join(NN, "pata_ai_%s_model.tflite" % t)
        bufs[t] = open(p, "rb").read()
    w = max(len(m.split("/")[-1]) for m in MARKERS)
    print("%-*s %s" % (w, "marker", "  ".join("%-9s" % t for t in TIERS)))
    for m in MARKERS:
        b = m.encode()
        row = [bufs[t].count(b) for t in TIERS]
        print("%-*s %s" % (w, m.split("/")[-1], "  ".join("%-9d" % v for v in row)))


if __name__ == "__main__":
    main()
