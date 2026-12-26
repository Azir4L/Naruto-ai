# -*- coding: utf-8 -*-
"""把 `runtime/_ch39.md` 幂等地追加/替换进 docs/BC_SCORE_FORENSICS.md。

★ 幂等策略：用 `\\n## 三十九、` 作 anchor。
   - 找不到 anchor  → 追加到文末
   - 找到 anchor    → 截断到 anchor，再插入正文（整章替换）

★ 编码：utf-8 + LF（不加 BOM）。PS 的 `Set-Content -Encoding UTF8` 会加 BOM，
   本项目已为此踩过五次。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch39.md")
ANCHOR = "\n## 三十九、"

SELFCHECK = [
    "## 三十九、受击场 24 对定稿",
    "39.0 三句话",
    "39.1 H24-A 判定",
    "39.2 把",
    "39.3 一次公式错误",
    "39.4 一个 falsy 陷阱",
    "39.5 三种剔除口径的真实含义",
    "39.6 本轮要改的既有结论",
    "39.7 正确的在线判据：打死率",
    "39.8 可复用结论",
    "−21.4",
    "−23.2",
    "−22.6",
    "2σ 39.2",
    "+13.023",
    "+12.721",
    "+0.302",
    "2σ 3.881",
    "94%",
    "21.5%",
    "2.3%",
    "5.4 倍",
    "92 对",
    "96.1",
    "+0.194",
    "2σ 0.175",
    "0.9884",
    "+0.81",
    "+0.48",
    "天花板效应",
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
        new = doc[:pos].rstrip() + "\n\n" + body + "\n"
        mode = "replace"

    with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)

    with io.open(DOC, "r", encoding="utf-8-sig") as f:
        chk = f.read()
    bad = [s for s in SELFCHECK if s not in chk]
    print("[ch39] mode=%s  行数 %d  字符 %d" % (
        mode, chk.count("\n") + 1, len(chk)))
    print("[ch39] 自检 %d 项  bad=%d" % (len(SELFCHECK), len(bad)))
    for s in bad:
        print("   MISS  %s" % s)
    print("[ch39] 连续问号 %d  BOM %s" % (
        chk.count("??"), chk.startswith("\ufeff")))
    for name in ("## 三十七、", "## 三十八、", "## 三十九、"):
        print("   %-12s @%d" % (name, chk.find(name)))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
