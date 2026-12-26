# -*- coding: utf-8 -*-
"""修 README 里「第四十条」系列被重复追加的问题，并把 _readme_ch40.py 的
替换逻辑改成**按系列**而不是「到下一个 ### 为止」。

同一次踩的第三个坑（前两个：docs 里 anchor 是最后一章、这里把系列当单节）：
这个 BLOCK 里有三个 `### ` 标题都属于「第四十条」系列
（`### 第四十条：` / `### 第四十条订正：` / `### 第四十条陷阱：`）。
`nxt = find("\\n### ", pos+1)` 找到的是**同一系列的第二条**，
于是 `cut = txt[:nxt]` 只截掉了第一条，后面的正文留着 → 再拼 BLOCK 就重复。

正确：向后扫描所有 `\\n### `，跳过标题以「第四十条」开头的，
第一个不是的才是本系列的结束边界。
"""
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
README = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
PREFIX = u"### 第四十条"


def series_end(txt, pos):
    """从 pos（系列第一条标题的起点）向后找第一个不属于本系列的 ### 标题。"""
    i = pos
    while True:
        j = txt.find(u"\n### ", i + 1)
        if j < 0:
            return len(txt)
        line = txt[j + 1:]
        if not line.startswith(PREFIX):
            return j
        i = j


def main():
    txt = io.open(README, "r", encoding="utf-8").read()
    idxs = []
    i = txt.find(PREFIX)
    while i >= 0:
        idxs.append(i)
        i = txt.find(PREFIX, i + 1)
    print(u"[fixr40] 第四十条系列标题 %d 处，位置 %s" % (len(idxs), idxs))
    if len(idxs) <= 3:
        print(u"[fixr40] 正好三节，无需修复")
        return 0
    # 保留第一段系列（到 series_end 为止），丢掉后面重复的部分
    end = series_end(txt, idxs[0])
    out = txt[:end].rstrip() + u"\n"
    io.open(README, "w", encoding="utf-8", newline="\n").write(out)
    t = io.open(README, "r", encoding="utf-8").read()
    print(u"[fixr40] 行数 %d 字符 %d 系列标题 %d 处 BOM %s"
          % (t.count(u"\n") + 1, len(t), t.count(PREFIX), t.startswith(u"\ufeff")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
