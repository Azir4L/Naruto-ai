# -*- coding: utf-8 -*-
"""把第二十八章追加/替换进 docs/BC_SCORE_FORENSICS.md（幂等）。

anchor：`\n## 二十八、` —— 已存在就整章替换，不存在就追加。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch28.md")
ANCHOR = "\n## 二十八、"

raw = io.open(SRC, encoding="utf-8").read()
body = raw.lstrip("\ufeff")
if not body.startswith("## 二十八、"):
    print("[ch28] ✗ _ch28.md 开头不是章标题，实际是: %r" % body[:40])
    sys.exit(1)

doc = io.open(DOC, encoding="utf-8").read()
pos = doc.find(ANCHOR)

if pos >= 0:
    # 找下一章起点；没有下一章就截到本章开头（不能取整篇，否则本章会叠一遍）
    nxt = doc.find("\n## 二十九、", pos + 1)
    cut = doc[:pos] if nxt < 0 else doc[:nxt]
    new = cut + "\n" + body.rstrip("\n") + "\n"
    mode = "replace"
else:
    new = doc.rstrip("\n") + "\n\n" + body.rstrip("\n") + "\n"
    mode = "append"

with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
    f.write(new)

lines = new.count("\n") + (0 if new.endswith("\n") else 1)
print("[ch28] %s 完成" % mode)
print("[ch28] 行数 %d  字符 %d" % (lines, len(new)))

# 自检
bad = 0
checks = [
    "## 二十八、",
    "### 28.0 三句话",
    "### 28.1 先说不成立的那五个（都写在跑之前，判据可查）",
    "### 28.2 真正的信号：不还手批次里的两组数字",
    "### 28.3 正式检验：池化组内方差 F 检验",
    "### 28.4 这一条把前面几章统一了",
    "### 28.5 那为什么 79 维更不稳？一个猜测（已在 §28.9 否证）",
    "### 28.6 一个副作用：`--fix-start` 落地了，但没能验证它想验证的东西",
    "### 28.7 下一步（按成本排序）",
    "### 28.8 可复用结论",
    "F = 2.124",
    "0.02346",
    "0.01104",
    "dof 22",
    "p ≈ 0.000",
    "1.734",
    "1.797",
    "0.550",
    "+0.151",
    "−0.070",
    "0.085",
    "0.181",
    "75.7",
    "66.3",
    "1.52",
    "54 局",
    "池化组内残差",
    "不是\"79 维更差\"，是\"79 维更不稳\"",
    "−0.0183",
    "17/34",
    "x=-2.811",
    "57 次",
    "dir3 +3.42",
    "从来没真走过",
    "均值 + 方差",
    "单拍",
]
for c in checks:
    if c not in new:
        print("[ch28] ✗ 缺: %s" % c)
        bad += 1

# 连续问号检查
q = 0
maxq = 0
for ch in new:
    if ch == "?":
        q += 1
        maxq = max(maxq, q)
    else:
        q = 0
if maxq >= 3:
    print("[ch28] ✗ 连续问号 %d 个" % maxq)
    bad += 1

# 章顺序
for tag in ("## 二十、", "## 二十一、", "## 二十二、", "## 二十三、",
            "## 二十四、", "## 二十五、", "## 二十六、", "## 二十七、", "## 二十八、"):
    p = new.find(tag)
    print("  %-14s @ %d" % (tag, p))
    if p < 0:
        bad += 1

print("[ch28] bad=%d" % bad)
sys.exit(0 if bad == 0 else 1)
