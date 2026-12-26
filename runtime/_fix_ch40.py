# -*- coding: utf-8 -*-
"""修 docs 里第四十章出现两次的问题：截断到**第一个** anchor 之前。

同一次踩两次同一个坑（`_doc_ch28.py` 已记过）：
  anchor 是**最后一章**时 `doc.find("\\n## ", pos+1)` 找的是**第二个副本**
  （就是上一次追加出来的那份），于是 `cut = doc[:nxt]` 把第一份也留下 →
  再拼 body 就变成两份。正确做法是先判断「下一个 ## 是否就是同一个 anchor」，
  或者干脆只保留 anchor 之前的部分（本章是最后一章，没有尾巴要留）。

本脚本只做一件事：`doc[:first_anchor]`，然后调用 `_doc_ch40.py` 重新追加。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
ANCHOR = u"\n## 四十、"


def main():
    doc = io.open(DOC, "r", encoding="utf-8").read()
    idxs = []
    i = doc.find(ANCHOR)
    while i >= 0:
        idxs.append(i)
        i = doc.find(ANCHOR, i + 1)
    print(u"[fix40] anchor 出现 %d 次，位置 %s" % (len(idxs), idxs))
    if len(idxs) <= 1:
        print(u"[fix40] 无需修复")
        return 0
    # 只保留第一个之外的重复段：从第二处开始全部丢掉（本章是最后一章）
    out = doc[:idxs[1]].rstrip() + u"\n"
    io.open(DOC, "w", encoding="utf-8", newline="\n").write(out)
    t = io.open(DOC, "r", encoding="utf-8").read()
    print(u"[fix40] 行数 %d 字符 %d anchor %d 次 BOM %s"
          % (t.count(u"\n") + 1, len(t), t.count(ANCHOR),
             t.startswith(u"\ufeff")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
