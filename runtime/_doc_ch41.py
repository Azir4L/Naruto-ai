# -*- coding: utf-8 -*-
"""把 runtime/_ch41.md 追加（或整章替换）进 docs/BC_SCORE_FORENSICS.md。

anchor = "\\n## 四十一、"。若已存在则整章替换（幂等），否则追加到文件末尾。
★ 踩过两次的坑：anchor 是最后一章时 doc.find("\\n## ", pos+1) 返回 -1，
  旧版写法 `cut = doc` 会把整篇文档拼进 body 前面导致整章出现两遍。
  正确写法：`cut = doc[:pos] if nxt < 0 else doc[:nxt]`。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch41.md")
ANCHOR = u"\n## 四十一、"

CHECKS = [
    u"## 四十一、H26",
    u"### 41.0 三句话",
    u"### 41.1 H26 假设与判据",
    u"### 41.2 分解式",
    u"### 41.3 两场景的分解",
    u"### 41.4 分辨力",
    u"### 41.5 受击场的 44.7% 零值",
    u"### 41.6 又一次恒真判据：S1",
    u"### 41.7 本轮要改写的既有表述",
    u"### 41.8 可复用结论",
    u"### 41.9 落盘",
    u"+0.06879",
    u"+0.13791",
    u"-0.07363",
    u"104.8%",
    u"158 对",
    u"49 对",
    u"2.12",
    u"1.46",
    u"44.7%",
    u"零值比例",
    u"缩小 -0.0%",
    u"恒等于全量均值",
    u"h26c_power.py",
    u"h26d_strat.py",
]


def main():
    raw = io.open(SRC, encoding="utf-8").read()
    body = raw.strip("\n")
    doc = io.open(DOC, encoding="utf-8").read()
    pos = doc.find(ANCHOR)
    if pos < 0:
        out = doc.rstrip() + "\n\n" + body + "\n"
        mode = "append"
    else:
        nxt = doc.find("\n## ", pos + 1)
        cut = doc[:pos] if nxt < 0 else doc[:nxt]
        out = cut.rstrip() + "\n\n" + body + "\n"
        mode = "replace"
    io.open(DOC, "w", encoding="utf-8", newline="\n").write(out)

    lines = out.count(u"\n") + 1
    bad = []
    for c in CHECKS:
        if c not in out:
            bad.append(c)
    q = u"\ufffd" * 2
    nq = out.count(u"?" * 2)
    print(u"[ch41] mode=%s 行数 %d 字符 %d 连续问号 %d bad=%d"
          % (mode, lines, len(out), nq, len(bad)))
    if bad:
        for c in bad:
            print(u"  MISS %s" % c)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
