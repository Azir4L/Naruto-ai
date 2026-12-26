# -*- coding: utf-8 -*-
"""把 runtime/_ch40.md 幂等并入 docs/BC_SCORE_FORENSICS.md（anchor: \\n## 四十、）。

用法：
    py -u runtime/_doc_ch40.py            # 有则整章替换，无则追加
    py -u runtime/_doc_ch40.py replace    # 强制替换（找不到就报错）

踩过的坑（本项目已记多次）：
  * 含中文的文件必须用 io.open(..., encoding="utf-8", newline="\\n") 写，
    走 PowerShell 的 Out-File / Set-Content 会带 BOM 或把中文变 `?`。
  * 章标题必须与 anchor 完全一致（`## 四十、` 两个井号）。写成 `# 四十、`
    会让脚本判成「没找到」并追加第二遍。
  * 替换时用 `cut.rstrip() + "\\n\\n" + body`，否则每次运行会多一行空行。
"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")
SRC = os.path.join(HERE, "_ch40.md")
ANCHOR = u"\n## 四十、"

# 章节 + 关键数字自检：全部必须出现至少 1 次（不是精确计数，
# 因为同一个数字在别的章也可能出现）。
SELFCHECK = [
    u"## 四十、",
    u"### 40.0 三句话",
    u"### 40.1 本轮假设（写在跑之前）",
    u"### 40.2 `ab_protocol.py`：十条口径",
    u"### 40.3 P7 的真解法",
    u"### 40.4 一个 falsy 陷阱",
    u"### 40.5 D4 的场景自适应",
    u"### 40.6 D6/D7",
    u"### 40.7 两个场景的完整对照",
    u"### 40.8 这一章改掉了什么",
    u"### 40.9 可复用结论",
    u"### 40.10 下一步",
    # 关键数字
    u"+2.902", u"2σ 2.550", u"+13.002", u"2σ 4.079",
    u"+0.200", u"0.180", u"−21.9", u"20.2", u"−7.9", u"18.2",
    u"−14.8", u"37.6", u"+0.1269", u"0.1200", u"+0.0270",
    u"0.6931", u"0.6253", u"0.0719", u"0.0430",
    u"232", u"223.2", u"269.1", u"252.3", u"267.1",
    u"0.9964", u"0.9884", u"0.9960", u"0.9893",
    u"p = 0.0386", u"p 0.0654", u"p=0.0654",
    u"52.2%", u"70.8%", u"43.6%", u"69.4%", u"38.5%", u"25.0%",
    u"UTF-16LE", u"_read_any", u"arm_mismatch", u"tag_of",
    u"kill_pct", u"ceiling_pct", u"len_samekill", u"McNemar",
    u"x or default", u"hp_o == 0.0",
]


def main(argv):
    if not os.path.isfile(SRC):
        print(u"[ch40] 缺正文 %s" % SRC)
        return 2
    body = io.open(SRC, "r", encoding="utf-8").read()
    body = body.replace(u"# 四十、", u"## 四十、", 1) \
        if body.startswith(u"# 四十、") else body
    body = body.strip("\n")

    doc = io.open(DOC, "r", encoding="utf-8").read()
    pos = doc.find(ANCHOR)
    if pos < 0:
        if len(argv) > 1 and argv[1] == "replace":
            print(u"[ch40] 要求 replace 但文档里没有 anchor")
            return 3
        out = doc.rstrip() + u"\n\n" + body + u"\n"
        mode = u"append"
    else:
        nxt = doc.find(u"\n## ", pos + 1)
        # ★★ 这里是第二次踩同一个坑：anchor 是**最后一章**时 nxt = -1，
        #    若 `cut = doc` 取整篇，就会把整章再追加一遍 → anchor 出现 2 次。
        #    `_doc_ch28.py` 当初就是这么错的，我在总结里写过，这里又犯了一次。
        #    正确：nxt < 0 时 cut 只保留 anchor 之前的部分。
        cut = doc[:pos] if nxt < 0 else doc[:nxt]
        out = cut.rstrip() + u"\n\n" + body + u"\n"
        mode = u"replace"

    if u"\ufeff" in out[:1]:
        out = out.lstrip(u"\ufeff")

    io.open(DOC, "w", encoding="utf-8", newline="\n").write(out)

    # 自检（重新读盘，验的是落盘结果不是内存字符串）
    txt = io.open(DOC, "r", encoding="utf-8").read()
    bad = []
    for s in SELFCHECK:
        if s not in txt:
            bad.append(s)
    # 顺序检查：四十章之后不能再出现四十章
    n_anchor = txt.count(ANCHOR)
    if n_anchor != 1:
        bad.append(u"anchor 出现 %d 次（应为 1）" % n_anchor)
    q = 0
    i = 0
    while True:
        i = txt.find(u"\ufffd", i)
        if i < 0:
            break
        q += 1
        i += 1
    lines = txt.count(u"\n") + 1
    print(u"[ch40] mode=%s 行数 %d 字符 %d 自检 %d 项 bad=%d 问号 %d BOM %s"
          % (mode, lines, len(txt), len(SELFCHECK), len(bad), q,
             txt.startswith(u"\ufeff")))
    for s in bad:
        print(u"  MISS %s" % s)
    return 0 if not bad else 4


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
