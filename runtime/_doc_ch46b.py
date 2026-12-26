# -*- coding: utf-8 -*-
"""_doc_ch46b.py — 把 runtime/_ch46b.md 追加进第四十六章的 46.9 / 46.10。

第四十六章已经落盘（`_doc_ch46.py`，到 46.8 为止），本脚本把 46.9/46.10 接到
46.8 之后、下一个 `\\n## ` 之前。幂等：连跑两次行数/字符数相同。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch46b.md")
ANCHOR = "\n### 46.9 "
CH46 = "\n## 四十六、"

MUST = [
    "### 46.9", "### 46.10",
    "0.5033", "0.7975", "0.668",
    "0.1042", "0.0138", "47.09%", "88.5%",
    "分布外坍缩", "4/4", "Δ+0.90220", "Δ−0.02271",
]


def main():
    doc = io.open(DOC, encoding="utf-8").read()
    add = io.open(SRC, encoding="utf-8").read()
    if not add.endswith("\n"):
        add += "\n"

    if ANCHOR in doc:
        # 已存在：从 46.9 处截到本章末尾（下一个 "\n## "），整段替换
        pos = doc.find(ANCHOR)
        nxt = doc.find("\n## ", pos + 1)
        cut = doc[:pos + 1] if nxt < 0 else doc[:nxt + 1]
        new = cut + add
        mode = "替换 46.9/46.10"
    else:
        p46 = doc.find(CH46)
        if p46 < 0:
            print("[ch46b] 找不到第四十六章，先跑 _doc_ch46.py")
            sys.exit(1)
        nxt = doc.find("\n## ", p46 + 1)
        if nxt < 0:
            # 第四十六章是最后一章 → 追加到文末
            base = doc if doc.endswith("\n") else doc + "\n"
            new = base + add
        else:
            # 插在 46.8 之后、下一章之前
            new = doc[:nxt] + "\n" + add + doc[nxt:]
        mode = "插入 46.9/46.10"

    io.open(DOC, "w", encoding="utf-8", newline="\n").write(new)

    chk = io.open(DOC, encoding="utf-8").read()
    miss = [m for m in MUST if m not in chk]
    print("[ch46b] %s  行 %d  字符 %d" % (mode, chk.count("\n") + 1, len(chk)))
    print("[ch46b] 46.9 出现 %d 次（应为 1）" % chk.count("\n### 46.9 "))
    print("[ch46b] 第四十六章出现 %d 次（应为 1）" % chk.count(CH46))
    print("[ch46b] 连续问号 %d（应为 0）" % chk.count("??"))
    if miss:
        print("[ch46b] MISS %r" % miss)
        sys.exit(1)
    print("[ch46b] 自检 %d 项 全部命中" % len(MUST))


if __name__ == "__main__":
    main()
