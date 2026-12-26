# -*- coding: utf-8 -*-
"""把 runtime/_ch43.md 追加/整章替换进 docs/BC_SCORE_FORENSICS.md（幂等）。

anchor = "\\n## 四十三、"。anchor 是最后一章时 nxt<0，必须 cut=doc[:pos]，
否则整篇会被拼进 body 前面导致整章出现两遍（§28、§40 各踩过一次）。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch43.md")
ANCHOR = u"\n## 四十三、"

CHECKS = [
    u"## 四十三、受击场「命中率 2.3%」的真因",
    u"### 43.1 H29 判据",
    u"### 43.2 活体实验",
    u"### 43.3 离线反证",
    u"### 43.4 边界：木桩场没反",
    u"### 43.5 结构性修复",
    u"### 43.6 接入",
    u"### 43.7 重算受击场",
    u"### 43.9 可复用结论",
    u"0.106412",
    u"0.042290",
    u"27.872",
    u"2.738",
    u"10.2 倍",
    u"18/18 = 100%",
    u"0x7c58f6566b00",
    u"0x7c58f6a5a840",
    u"dmg_true",
    u"+0.1683",
    u"+13.0225",
    u"hp_sanity.py",
    u"h29_swapped.py",
    u"h29_scene_swap.py",
    u"h29_hpfix_recompute.py",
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
    print(u"[ch43] mode=%s 行数 %d 字符 %d BOM %s 问号 %d bad=%d"
          % (mode, out.count(u"\n") + 1, len(out),
             raw_b[:3] == b"\xef\xbb\xbf", out.count(u"?" * 2), len(bad)))
    for c in bad:
        print(u"  MISS %s" % c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
