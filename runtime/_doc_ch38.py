# -*- coding: utf-8 -*-
"""把 `runtime/_ch38.md` 幂等地追加/替换进 docs/BC_SCORE_FORENSICS.md。

★ 幂等策略：用 `\n## 三十八、` 作 anchor。
   - 找不到 anchor  → 追加到文末
   - 找到 anchor    → 截断到 anchor，再插入正文（整章替换）

★ 编码：一律 utf-8 + LF（不加 BOM），与项目既有文档一致。
   PowerShell 的 `Set-Content -Encoding UTF8` 会加 BOM，导致 ast/断言全挂，
   这个坑本项目已踩过四次。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch38.md")
ANCHOR = "\n## 三十八、"

SELFCHECK = [
    "## 三十八、把「79 维线上更差」拆到底",
    "38.0 三句话",
    "38.1 H24 判据",
    "38.2 B 组先被自己的实现打掉",
    "38.3 三口径对账",
    "38.4 局长混淆",
    "38.5 但受击场没有被局长混淆",
    "38.6 但「局长」这个指标本身不可复现",
    "38.7 「多按次数」口径重算",
    "38.8 这是第四次",
    "38.9 本轮需要改写的既有结论",
    "38.10 可复用结论",
    "+2.902",
    "2.478",
    "−0.217",
    "−0.478",
    "76.2%",
    "+0.48",
    "+14.56",
    "+13.64",
    "6.3%",
    "−53.0".replace("−", "-"),
    "+0.0",
    "−13.2",
    "7.60",
    "3.79",
    "1.95 倍",
    "300 拍",
    "天花板效应",
    "max(1,cn)",
]


def main():
    with io.open(SRC, "r", encoding="utf-8-sig") as f:
        body = f.read().replace("\r\n", "\n").strip("\n")
    with io.open(DOC, "r", encoding="utf-8-sig") as f:
        doc = f.read().replace("\r\n", "\n")

    pos = doc.find(ANCHOR)
    if pos < 0:
        new = doc.rstrip() + "\n\n" + body + "\n"
        mode = "append"
    else:
        cut = doc[:pos]
        new = cut.rstrip() + "\n\n" + body + "\n"
        mode = "replace"

    with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)

    # 自检
    with io.open(DOC, "r", encoding="utf-8-sig") as f:
        chk = f.read()
    bad = [s for s in SELFCHECK if s not in chk]
    print("[ch38] mode=%s  行数 %d  字符 %d" % (
        mode, chk.count("\n") + 1, len(chk)))
    print("[ch38] 自检 %d 项  bad=%d" % (len(SELFCHECK), len(bad)))
    for s in bad:
        print("   MISS  %s" % s)
    print("[ch38] 连续问号 %d  BOM %s" % (
        chk.count("??"), chk.startswith("\ufeff")))
    for name in ("## 三十四、", "## 三十五、", "## 三十六、", "## 三十七、",
                 "## 三十八、"):
        print("   %-12s @%d" % (name, chk.find(name)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
