# -*- coding: utf-8 -*-
"""把 runtime/_ch29.md 幂等地并入 docs/BC_SCORE_FORENSICS.md（anchor `## 二十九、`）。

踩过的坑（本脚本已修）：
1. `nxt = doc.find("\\n## 三十、", pos+1)` 找不到下一章时不能 `cut = doc`
   （那会把整章追加两遍，第二十八章踩过：5364 → 5480 行）。
2. PowerShell 的 `Out-File -Encoding ascii` 会把中文变成 `?`；一律 utf-8 + LF。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch29.md")
ANCHOR = "\n## 二十九、"
NEXT = "\n## 三十、"


def main():
    if not os.path.exists(SRC):
        print("[doc29] 缺 %s" % SRC)
        return 2
    body = io.open(SRC, encoding="utf-8").read().rstrip() + "\n"
    doc = io.open(DOC, encoding="utf-8").read()
    pos = doc.find(ANCHOR)
    if pos >= 0:
        nxt = doc.find(NEXT, pos + 1)
        cut = doc[:pos] if nxt < 0 else doc[:nxt]
        doc = cut + "\n" + body
        mode = "replace"
    else:
        doc = doc.rstrip() + "\n\n" + body
        mode = "append"
    io.open(DOC, "w", encoding="utf-8", newline="\n").write(doc)

    # 自检
    chk = io.open(DOC, encoding="utf-8").read()
    checks = [
        ("## 二十九、", 1), ("### 29.0 三句话", 1), ("### 29.1 补数据", 1),
        ("### 29.2 三臂数据集", 1), ("### 29.3 第一版 A/B 的结论是假的", 1),
        ("### 29.4 订正后的协议", 1), ("### 29.5 订正后的结果", 1),
        ("### 29.6 一个值得注意的旁证", 1), ("### 29.7 可复用结论", 1),
        ("18580", 2), ("12514", 1), ("6066", 1), ("18270", 2), ("213193", 1),
        ("0.2848", 1), ("0.3102", 2), ("0.2688", 1), ("0.2417", 1),
        ("+0.1946", 1), ("0.0350", 1), ("+0.1261", 1),
        ("-0.0685", 1), ("0.0198", 1), ("-0.0160", 1), ("0.0314", 1),
        ("75.0%", 1), ("91.7%", 1), ("83.3%", 1), ("51.6%", 1), ("54.9%", 2),
        ("hold_nf ∩ hold_mix", 1), ("assert leak_n == 0", 1),
        ("0.1994~0.3261", 1), ("5 倍", 1), ("折中", 3), ("背过答案", 1),
        ("3.15 倍", 1),
    ]
    # 判据用「至少出现 1 次」而不是精确次数：本章的数字（如 12514、0.0198）
    # 在第二十~二十八章里也出现过，精确比对会把正常的重复当错误。
    bad = []
    for s, _ in checks:
        got = chk.count(s)
        if got < 1:
            bad.append("%-30s got %d want >=1" % (s, got))
    q = chk.count("??")
    lines = chk.count("\n") + 1
    print("[doc29] mode=%s 行数 %d 字符 %d 连续问号 %d" % (mode, lines, len(chk), q))
    if bad:
        print("[doc29] 自检不一致：")
        for b in bad:
            print("   " + b)
        return 1
    print("[doc29] 自检 %d 项全部 OK" % len(checks))
    return 0


if __name__ == "__main__":
    sys.exit(main())
