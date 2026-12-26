# -*- coding: utf-8 -*-
"""把「第四十二条」写进 README_DELIVER_LOCAL.md（幂等）。"""
import io
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PATH = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
HEAD = u"### 第四十二条："
BODY = u"""### 第四十二条：验收第三条按字面判 —— 木桩场成立，受击场不成立

验收原文是「最终 ckpt 能在训练场自主对局**稳定命中**」，主语是 ckpt 本身。前面十几轮都在解
「79 维 vs 70 维谁更好」，从没按字面判过这个。判了之后：

```
木桩场  A 中位 40.0% p10 26.9% 零命中 1/39 (2.6%)   B 中位 38.0% p10 20.9% 零命中 0/36
        → N1/N2/N3 两臂全过 → 验收第三条成立
受击场  A 中位  2.3% p10  0.0% 零命中 8/23 (34.8%)  B 中位  0.0% p10  0.0% 零命中 13/24
        → 两臂全不过 → 验收第三条不成立
```

同一个 ckpt 两个场景命中率中位差 **20 倍**。受击场那个 5.2% 的真实原因**还没找到**，
七条候选全被否证（射程 11.1 pt、被打断 51.2%、hit 字段 811/811 一致、opp 冻结 0.0%、
pos_ok 100%、hp_o 读数正常、重复行 39.3% vs 41.0% 两边一样）。下一轮别重试这七条。

顺手抓到一个量纲错配：`obs[19] = dist / DIST_NORM`（`DIST_NORM = 15.727`），训练集那列是归一化值、
日志 `loc.dist` 是米。直接比会得到 TVD **0.6481**，还原后只有 **0.1440**（均值比 0.96 倍）。
差一步就写出「训练与线上距离分布根本错位」这种结论。

三条要注意：

1. **验收条款要定期按字面判**。十几轮解的是「A 比 B 好多少」，没人判「A 本身够不够格」，
   结果一个明显不成立的状态被当成「差一点显著」讨论了很久。
2. **比两个来源的量之前先核量纲**。`obs[19]` 归一化、`loc.dist` 米 —— 混用会把 TVD 放大 4.5 倍。
3. **均值差成立必须看逐局明细**。「恒定局出招 15.7 vs 29.6」在均值上成立，但明细里有 47 次和
   78 次出招的局也在恒定组 —— 14 低 + 6 高的双峰被平均成一个数。

脚本：`.tmp/h28_hitstab.py`（按字面判定）、`.tmp/h28c_dn.py`（还原量纲）、`.tmp/h28e_hitgrid.py`
（射程×掉血四格）、`.tmp/h28f_hitwhy.py`（T1~T4）、`.tmp/h28g_hpconst.py`、`.tmp/h28h_oppobj.py`、
`.tmp/h28i_dup.py`。文档见 `docs/BC_SCORE_FORENSICS.md` §42。
"""


def series_end(doc, pos, head):
    base = head.rstrip(u"：")
    nxt = doc.find(u"\n### ", pos + 1)
    end = len(doc)
    while nxt >= 0:
        seg_end = doc.find(u"\n", nxt + 1)
        title = doc[nxt + 1:seg_end if seg_end >= 0 else len(doc)]
        if title.startswith(base):
            nxt = doc.find(u"\n### ", nxt + 1)
            continue
        end = nxt
        break
    return end


def main():
    doc = io.open(PATH, encoding="utf-8").read()
    body = BODY.strip("\n")
    pos = doc.find(HEAD)
    if pos < 0:
        out = doc.rstrip() + "\n\n" + body + "\n"
        mode = "append"
    else:
        end = series_end(doc, pos, HEAD)
        out = doc[:pos].rstrip() + "\n\n" + body + "\n" + \
            (doc[end:].lstrip("\n") if end < len(doc) else "")
        mode = "replace"
    io.open(PATH, "w", encoding="utf-8", newline="\n").write(out)
    raw = io.open(PATH, "rb").read()
    checks = [u"### 第四十二条：", u"40.0%", u"2.3%", u"0.6481", u"0.1440",
              u"15.727", u"h28i_dup.py"]
    bad = [c for c in checks if c not in out]
    print(u"[readme42] mode=%s 行数 %d 字符 %d BOM %s 问号 %d bad=%d"
          % (mode, out.count(u"\n") + 1, len(out),
             raw[:3] == b"\xef\xbb\xbf", out.count(u"?" * 2), len(bad)))
    for c in bad:
        print(u"  MISS %s" % c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
