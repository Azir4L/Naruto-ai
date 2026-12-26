# -*- coding: utf-8 -*-
"""把 §35.0 / §35.5 / §34.6 的结论句改成与 §35.8 + §36 一致（数字一个不动）。

★ 为什么必须改：35.0 的「三句话」和 35.5 的标题写的是
   「79 维的线上副作用是斜向走位后不再出招」，把 2.86% 当成缺陷；
   35.8 加上训练集基线后（专家四斜档 P(cast)=3.77%）结论反了 ——
   79 维忠实、70 维 3.9 倍偏离。
   正文里补了 35.8/36 两章，但**开头的三句话不改，读者只读开头就会读反**。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "docs", "BC_SCORE_FORENSICS.md")

doc = io.open(DOC, encoding="utf-8").read()
edits = []

# ── 1) §35.0 三句话：加一句指向 35.8 / 36 的订正 ──
OLD = """H22 的原假设（`prev_move` 整体闭环把 79 维拖离专家分布）**被自己的数据否证** ——
70 维的 `prev_move` 反而更粘、更偏 still，却出招更多；真正的断层在**斜向档**：
四斜（1/3/4/5）的 `cast` 率 `14.68% → 2.86%`（比值 **0.19**），而四正 0.99、
still 0.95 都毫无差异。所以 `--hist-move` 的线上副作用**不是全局保守，是
「斜向走位之后不再出招」这一条**。"""
NEW = """H22 的原假设（`prev_move` 整体闭环把 79 维拖离专家分布）**被自己的数据否证** ——
70 维的 `prev_move` 反而更粘、更偏 still，却出招更多；**唯一有差异的档是斜向**：
四斜（1/3/4/5）的 `cast` 率 `14.68% → 2.86%`（比值 **0.19**），而四正 0.99、
still 0.95 都毫无差异。

> ★ **本节 35.5 的第一版结论（「79 维斜向走位后几乎不出招是副作用」）在 35.8 被推翻**：
> 加上训练集基线后，专家在四斜档的 `P(cast)` 只有 **3.77%** —— 79 维的 2.86% 是
> **忠实复现**，70 维的 14.68% 才是 **3.9 倍偏离**。35.0~35.7 保留第一版的推理过程
> 作为「为什么这个基线是必需的」的证据；最终结论见 **35.8 与第三十六章**。"""
if OLD in doc:
    doc = doc.replace(OLD, NEW, 1)
    edits.append("35.0 订正框")
else:
    print("  [skip] 35.0 原文未匹配")

# ── 2) §35.5 标题加标注 ──
OLD = "### 35.5 决定性切片（`.tmp/h22_diag.py`）"
NEW = "### 35.5 决定性切片（`.tmp/h22_diag.py`）—— 读法在 35.8 被推翻，数字仍成立"
if OLD in doc:
    doc = doc.replace(OLD, NEW, 1)
    edits.append("35.5 标题")
else:
    print("  [skip] 35.5 标题未匹配")

# ── 3) §34.6 加指向 ──
OLD = "### 34.6 验收第三条的正确状态"
NEW = "### 34.6 验收第三条的正确状态（★ 判据本身在第三十六章 36.4 被改写）"
if OLD in doc:
    doc = doc.replace(OLD, NEW, 1)
    edits.append("34.6 标题")
else:
    print("  [skip] 34.6 标题未匹配")

# ── 4) 文档头部的「最后更新」行补一句 ──
for old_head in ["最后更新：2026-11-14", "最后更新: 2026-11-14"]:
    if old_head in doc:
        break
else:
    old_head = None

io.open(DOC, "w", encoding="utf-8", newline="\n").write(doc)
print("[fix] 完成 %d 处：%s" % (len(edits), " / ".join(edits)))
print("[fix] 行数 %d  字符 %d  连续问号 %d" % (
    doc.count("\n") + 1, len(doc), doc.count("？？")))

bad = 0
for k in ["在 35.8 被推翻", "最终结论见", "读法在 35.8 被推翻", "36.4 被改写"]:
    if k not in doc:
        print("  MISS %r" % k)
        bad += 1
print("[fix] 自检 bad=%d" % bad)
raise SystemExit(0 if bad == 0 else 1)
