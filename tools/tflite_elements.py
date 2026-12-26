"""从官方 tflite 里取出「元素表」——element_ids[120] 对应的嵌入权重。

## 为什么这是最有价值的一条线

官方 `pata_ai_*.tflite` 的输入里有：

    element_ids[1,120]        ← 场上 120 个元素（技能/秘卷/通灵/通灵技/道具）的 one-hot/ID
    element_normals[1,2280]   ← 2280 = 120 × 19，每元素 19 维标量（等级/冷却/剩余次数...）

模型必然要把 `element_ids` 变成一个向量才能和别的特征拼接。这个变换要么是
  (a) `FULLY_CONNECTED(120 → d)`，权重矩阵形状 [d, 120] 或 [120, d]
  (b) `EMBEDDING_LOOKUP`，表形状 [120, d]
两种情况下，**每行/每列就是一个元素的 d 维数值编码**。

如果拿到它，就等于拿到了官方对「所有技能/秘卷/通灵」的统一数值表示 ——
比我从攻略网站抄表准得多，而且自带「官方认为哪些属性重要」的归纳偏置。

## 本脚本干什么

1. 列出所有张量名 + 形状 + 量化参数
2. 找出「元素表」候选：任何维度含 120（或 121）的常量权重
3. dump 成 npy + 打印前几行，让人眼判断是不是有结构的（比如某列全相等、
   某些行成簇 —— 同类型技能会聚在一起）

用法：
  py -u tools/tflite_elements.py --model models/nn/pata_ai_anbu_model.tflite --list
  py -u tools/tflite_elements.py --model models/nn/pata_ai_anbu_model.tflite --dump 120 --out models/nn/element_table.npy
"""
import argparse
import os
import sys

import numpy as np

os.environ.setdefault("TF_CPP_MIN_LOG_LEVEL", "3")

try:
    from ai_edge_litert.interpreter import Interpreter, OpResolverType
    _RESOLVER = OpResolverType.BUILTIN_WITHOUT_DEFAULT_DELEGATES
except Exception:
    try:
        from tensorflow.lite.python.interpreter import Interpreter
        _RESOLVER = None
    except Exception:
        Interpreter = None
        _RESOLVER = None


def make_interp(path):
    if Interpreter is None:
        raise SystemExit("没有 tflite 运行时（ai_edge_litert / tensorflow 都不可用）")
    kw = dict(model_path=path, experimental_preserve_all_tensors=True)
    if _RESOLVER is not None:
        kw["experimental_op_resolver_type"] = _RESOLVER
    it = Interpreter(**kw)
    it.allocate_tensors()
    return it


def list_tensors(it):
    print("%-4s %-52s %-22s %s" % ("#", "name", "shape", "dtype"))
    print("-" * 100)
    for d in it.get_tensor_details():
        try:
            sh = list(d["shape"])
        except Exception:
            sh = []
        nm = d["name"] if d["name"] else "<anon>"
        print("%-4d %-52s %-22s %s" % (d["index"], nm[:52], str(sh)[:22], d["dtype"].__name__))
    ins = it.get_input_details()
    outs = it.get_output_details()
    print()
    print("输入 %d 个：" % len(ins))
    for d in ins:
        print("  %-28s %s %s" % (d["name"], list(d["shape"]), d["dtype"].__name__))
    print("输出 %d 个：" % len(outs))
    for d in outs:
        print("  %-28s %s %s" % (d["name"], list(d["shape"]), d["dtype"].__name__))


def find_tables(it, target=120, tol=2):
    """找维度里含 target(±tol) 的常量张量（权重/嵌入表）。"""
    hits = []
    for d in it.get_tensor_details():
        sh = list(d["shape"])
        if not sh:
            continue
        if not any(abs(int(x) - target) <= tol for x in sh):
            continue
        t = it.get_tensor(d["index"])
        a = np.array(t)
        if a.size == 0:
            continue
        # 量化张量：反量化后再看
        try:
            q = d.get("quantization_parameters") or {}
            scales = q.get("scales")
            if scales is not None and len(scales) > 0 and a.dtype != np.float32:
                a = a.astype(np.float32) * float(scales[0])
        except Exception:
            a = a.astype(np.float32)
        hits.append({"index": d["index"], "name": d["name"], "shape": sh,
                     "arr": a, "dtype": str(a.dtype)})
    return hits


def describe(a, name):
    print()
    print("== %s  shape=%s  dtype=%s  size=%d" % (name, a.shape, a.dtype, a.size))
    f = np.asarray(a, dtype=np.float32)
    print("   值域 [%.4f, %.4f]  mean %.5f  std %.5f"
          % (float(f.min()), float(f.max()), float(f.mean()), float(f.std())))
    # 找「120」那一维，把另一维当特征维
    ax = None
    for i, s in enumerate(f.shape):
        if abs(int(s) - 120) <= 2:
            ax = i
            break
    if ax is None:
        print("   （没有 120 维，跳过行分析）")
        return
    M = f if ax == 0 else np.moveaxis(f, ax, 0)
    M = M.reshape(M.shape[0], -1)
    print("   按元素展开：%d 个元素 × %d 维" % M.shape)
    # 结构诊断
    col_const = int(np.sum(np.std(M, axis=0) < 1e-8))
    print("   恒定列 %d / %d" % (col_const, M.shape[1]))
    row_dup = M.shape[0] - len(np.unique(np.round(M, 6), axis=0))
    print("   完全重复行 %d / %d" % (row_dup, M.shape[0]))
    print("   前 4 行前 10 维：")
    for i in range(min(4, M.shape[0])):
        print("     [%3d] %s" % (i, " ".join("%+.4f" % v for v in M[i][:10])))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="models/nn/pata_ai_anbu_model.tflite")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--target", type=int, default=120)
    ap.add_argument("--dump", type=int, default=0, help="dump 第 N 个候选（从 0 起）")
    ap.add_argument("--out", default="")
    a = ap.parse_args()

    if not os.path.exists(a.model):
        raise SystemExit("找不到模型：%s" % a.model)
    it = make_interp(a.model)
    print("[tfl] %s  (%d 字节)" % (a.model, os.path.getsize(a.model)))

    if a.list:
        list_tensors(it)
        return 0

    hits = find_tables(it, a.target)
    print("[tfl] 维度含 %d(±2) 的张量：%d 个" % (a.target, len(hits)))
    for i, h in enumerate(hits):
        print("  [%2d] %-46s %-20s %s" % (i, (h["name"] or "<anon>")[:46],
                                          str(h["shape"])[:20], h["dtype"]))
    if not hits:
        print("  没有候选。换个 --target 或在 --list 里找别的维度。")
        return 0

    idx = a.dump if 0 <= a.dump < len(hits) else 0
    h = hits[idx]
    describe(h["arr"], "%s(#%d)" % (h["name"], h["index"]))
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        np.save(a.out, h["arr"])
        print("\n[save] %s" % a.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
