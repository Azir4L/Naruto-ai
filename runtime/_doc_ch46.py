# -*- coding: utf-8 -*-
"""_doc_ch46.py — 把 runtime/_ch46.md 幂等落进 docs/BC_SCORE_FORENSICS.md。

anchor 是 "\\n## 四十六、"：
- 已存在 → 从该处截到下一个 "\\n## " 之前，整章替换
- 不存在 → 追加到文件末尾

★ 踩坑记录：`cut = doc[:pos + 1] if nxt < 0 else doc[:nxt + 1]`
  这一行是第 3 次同形状修正（前两次见第 24/43 章）。写成 `doc[:pos]`
  会丢换行，写成 `doc[:nxt]` 会吃掉下一章标题的第一个 `#`。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch46.md")
ANCHOR = "\n## 四十六、"

MUST = [
    "## 四十六、",
    "46.1", "46.2", "46.3", "46.4", "46.5", "46.6", "46.7", "46.8",
    "H32-1", "H32-2", "H32-3",
    "Δ+0.0033", "0.3353", "0.3386",
    "9.2%", "11.9%", "0.1042",
    "第 14 个静默失效", "第 15 个静默失效",
    "closeswing", "combostill", "combo_cast", "combo_walk",
    "BAND_ATK_TOL", "_NEAR_EXIT", "SKILL_GATE",
    "1266", "1046", "11.9%", "253",
]


def main():
    doc = io.open(DOC, encoding="utf-8").read()
    add = io.open(SRC, encoding="utf-8").read()
    if not add.endswith("\n"):
        add += "\n"

    pos = doc.find(ANCHOR)
    if pos >= 0:
        nxt = doc.find("\n## ", pos + 1)
        cut = doc[:pos + 1] if nxt < 0 else doc[:nxt + 1]
        new = cut + add
        mode = "替换"
    else:
        base = doc if doc.endswith("\n") else doc + "\n"
        new = base + "\n" + add
        mode = "追加"

    io.open(DOC, "w", encoding="utf-8", newline="\n").write(new)

    chk = io.open(DOC, encoding="utf-8").read()
    miss = [m for m in MUST if m not in chk]
    print("[ch46] %s  行 %d  字符 %d" % (mode, chk.count("\n") + 1, len(chk)))
    print("[ch46] 章标题出现 %d 次（应为 1）" % chk.count("\n## 四十六、"))
    print("[ch46] 连续问号 %d（应为 0）" % chk.count("??"))
    if miss:
        print("[ch46] MISS %r" % miss)
        sys.exit(1)
    print("[ch46] 自检 %d 项 全部命中" % len(MUST))


if __name__ == "__main__":
    main()
