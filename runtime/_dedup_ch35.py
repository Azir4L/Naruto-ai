# -*- coding: utf-8 -*-
"""修掉 _fix_ch35.py 非幂等造成的重复后缀。

根因：脚本用 `OLD in doc` 判断，而 `OLD` 是标题的**前缀**（`### 35.5 决定性切片（...）`），
标题改成 `... —— 读法在 35.8 被推翻` 之后，`OLD` 仍然在文档里 → 第二次运行又追加一遍。
教训：**用前缀做 replace 的前提是替换后的串不再包含该前缀** —— 这里不成立。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")

doc = io.open(DOC, encoding="utf-8").read()
n = 0

SUF1 = "（★ 判据本身在第三十六章 36.4 被改写）"
while SUF1 * 2 in doc:
    doc = doc.replace(SUF1 * 2, SUF1)
    n += 1

SUF2 = "—— 读法在 35.8 被推翻，数字仍成立"
while SUF2 * 2 in doc:
    doc = doc.replace(SUF2 * 2, SUF2)
    n += 1

io.open(DOC, "w", encoding="utf-8", newline="\n").write(doc)
print("[dedup] 修了 %d 处重复后缀" % n)
print("[dedup] 行数 %d  字符 %d" % (doc.count("\n") + 1, len(doc)))

bad = 0
for k in [SUF1 * 2, SUF2 * 2]:
    if k in doc:
        print("  STILL DUP %r" % k)
        bad += 1
for k in ["### 34.6 验收第三条的正确状态" + SUF1,
          "—— 读法在 35.8 被推翻，数字仍成立"]:
    if k not in doc:
        print("  MISS %r" % k)
        bad += 1
print("[dedup] 自检 bad=%d  连续问号 %d" % (bad, doc.count("？？")))
raise SystemExit(0 if bad == 0 else 1)
