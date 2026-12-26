# -*- coding: utf-8 -*-
"""_doc_ch45.py — 把 runtime/_ch45.md 幂等落进 docs/BC_SCORE_FORENSICS.md。

anchor 是 "\\n## 四十五、"：
- 已存在 → 从该处截到下一个 "\\n## " 之前，整章替换
- 不存在 → 追加到文件末尾

幂等：连跑两次结果逐字节相同。含中文，一律 io.open(encoding="utf-8", newline="\\n")。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch45.md")
ANCHOR = "\n## 四十五、"

MUST = [
    "## 四十五、",
    "45.1", "45.2", "45.3", "45.4", "45.5",
    "45.6", "45.7", "45.8", "45.9", "45.10",
    "S1", "S2", "S3", "E1", "O1",
    "GATE_WANT", "GATE_BANDS", "GATE_COMBO_N",
    "COOLDOWN_INF", "ULT_NAMES", "0.60",
    "combo_cast", "combo_walk",
    "0.1045", "0.0572", "1.83", "3.7×",
    "第 13 个静默失效",
    "每命中伤害",
]


def main():
    doc = io.open(DOC, encoding="utf-8").read()
    add = io.open(SRC, encoding="utf-8").read()
    if not add.endswith("\n"):
        add += "\n"
    # 正文自身以 "## 四十五、" 开头，拼接时只需要一个换行
    body = add

    pos = doc.find(ANCHOR)
    if pos >= 0:
        # 找下一个章节标题
        nxt = doc.find("\n## ", pos + 1)
        cut = doc[:pos + 1] if nxt < 0 else doc[:nxt + 1]
        new = cut + body
        mode = "替换"
    else:
        base = doc if doc.endswith("\n") else doc + "\n"
        new = base + "\n" + body
        mode = "追加"

    io.open(DOC, "w", encoding="utf-8", newline="\n").write(new)

    # 自检
    chk = io.open(DOC, encoding="utf-8").read()
    miss = [m for m in MUST if m not in chk]
    print("[ch45] %s  行 %d  字符 %d" % (mode, chk.count("\n") + 1, len(chk)))
    print("[ch45] 章标题出现 %d 次（应为 1）" % chk.count("\n## 四十五、"))
    print("[ch45] 连续问号 %d（应为 0）" % chk.count("??"))
    if miss:
        print("[ch45] MISS %r" % miss)
        sys.exit(1)
    print("[ch45] 自检 %d 项 全部命中" % len(MUST))


if __name__ == "__main__":
    main()
