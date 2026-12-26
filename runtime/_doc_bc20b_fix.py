# -*- coding: utf-8 -*-
"""_doc_bc20b_fix.py —— 用修正版替换 docs 第二十章的 20.11 节（anchor 幂等）。

原 20.11（`### 20.11 依赖性实测：现有权重在真 CD 观测上塌掉`）里报的
80.6% / 20.2% 是用错位一位的 CDMAP 算出来的，已作废。本脚本把整节替换成
`runtime/_ch20b_fix.md`，标题保留 `### 20.11`，并在标题里标注「修正版」。

幂等：先找 `### 20.11` 起点和下一个 `### 20.12` 起点，把中间整段换掉。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch20b_fix.md")

with io.open(SRC, encoding="utf-8") as f:
    new_sec = f.read().rstrip() + "\n\n"

with io.open(DOC, encoding="utf-8") as f:
    txt = f.read()

A0 = "### 20.11 "
A1 = "### 20.12 "
i = txt.find(A0)
j = txt.find(A1)
if i < 0 or j < 0 or j < i:
    raise SystemExit("[doc] anchor 未找到 20.11@%d 20.12@%d" % (i, j))

old_len = j - i
txt2 = txt[:i] + new_sec + txt[j:]

with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
    f.write(txt2)

# ---- 自检 ----
checks = [
    ("### 20.11 ", True), ("20.11.1 错在一张三处不一致的表", True),
    ("20.11.5 那奥义为什么被乱放", True), ("80.6% / 20.2%` 作废", True),
    ("cd_only` 与 `base` 逐位相同", True), ("CD 门控的净贡献是 +0.0000", True),
    ("33.6%", True), ("43.1%", True), ("20.9%", True),
    ("### 20.12 下一步", True),
    ("预测出招中 CD 未就绪 154/191 = 80.6%", False),
    ("从 20.2% 涨到 80.6%", False),
]
print("[doc] 20.11 原长 %d 字符，新长 %d 字符" % (old_len, len(new_sec)))
bad = 0
for s, want in checks:
    got = s in txt2
    ok = got == want
    if not ok:
        bad += 1
    print("  [%s] %-42s want=%s got=%s" % ("OK" if ok else "BAD", s[:42], want, got))

print("[doc] 连续问号 %d 处" % txt2.count("??"))
print("[doc] 总行数 %d  字符 %d" % (txt2.count("\n") + 1, len(txt2)))
print("[doc] bad=%d" % bad)
if bad:
    raise SystemExit(1)
