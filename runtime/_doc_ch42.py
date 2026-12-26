# -*- coding: utf-8 -*-
"""把 runtime/_ch42.md 追加/整章替换进 docs/BC_SCORE_FORENSICS.md（幂等）。

anchor = "\\n## 四十二、"。anchor 是最后一章时 nxt<0，必须 cut=doc[:pos]，
否则整篇会被拼进 body 前面导致整章出现两遍（§28、§40 各踩过一次）。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch42.md")
ANCHOR = u"\n## 四十二、"

CHECKS = [
    u"## 四十二、把验收第三条按字面判一遍",
    u"### 42.1 H28 判据",
    u"### 42.2 按字面判的结果",
    u"### 42.3 顺手抓到的量纲错配",
    u"### 42.4 受击场命中率崩塌",
    u"### 42.5 一个反直觉的细节",
    u"### 42.6 本轮要改的表述",
    u"### 42.7 可复用结论",
    u"40.0%/38.0%",
    u"2.3%/0.0%",
    u"8/23",
    u"13/24",
    u"0.6481",
    u"0.1440",
    u"DIST_NORM",
    u"15.727",
    u"0.96 倍",
    u"41.7%",
    u"+29.7 pt",
    u"39.3% vs 41.0%",
    u"2.16 m",
    u"1.66 m",
    u"h28c_dn.py",
    u"h28i_dup.py",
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
    raw_b = io.open(DOC, "rb").read()
    bad = [c for c in CHECKS if c not in out]
    print(u"[ch42] mode=%s 行数 %d 字符 %d BOM %s 问号 %d bad=%d"
          % (mode, out.count(u"\n") + 1, len(out),
             raw_b[:3] == b"\xef\xbb\xbf", out.count(u"?" * 2), len(bad)))
    for c in bad:
        print(u"  MISS %s" % c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
