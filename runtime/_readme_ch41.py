# -*- coding: utf-8 -*-
"""把「第四十一条」写进 naruto-ai/README_DELIVER_LOCAL.md（幂等）。

★ 坑（§40 踩过）：README 里同一「第X条」系列可能有多个 `### ` 标题（如「第四十条」
  下挂了「订正」「陷阱」两条）。用 `nxt = find("\\n### ", pos+1)` 只会截掉第一条，
  后面的会被重复追加。这里用 series_end() 跳过所有以「第四十一条」开头的标题。
"""
import io
import os
import re

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PATH = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
HEAD = u"### 第四十一条："
BODY = u"""### 第四十一条：`dmg` 与 `cast` 不同源，但那 0.069 被分辨力挡住了

§40 的判据表里 `dmg_dealt +0.1269 (2σ 0.1200) ★`，而 `per_cast` 两个场景都不显著。差一步就写成
「70 维只是打得多、不是打得狠」。把 `Δdmg` 乘性分解（局长 × 出招率 × 每次伤害）之后：

```
木桩场  Δdmg +0.12692     出招率项 +0.13791(+108.7%) / 每次伤害项 +0.06879(+54.2%) / 局长项 -0.07363(-58.0%)
受击场  Δdmg +0.02701     出招率项 +0.11014(+407.7%) / 每次伤害项 -0.08204(-303.7%) / 局长项 -0.00354
```

木桩场三项同向可加、覆盖实测 104.8% —— **每次伤害项占 54%，不是零**。它不显著是因为分辨力：
`per_cast` 要 **158 对**才够 2σ，现有 35 对（`2σ/|Δ| = 2.12`）。受击场那组数字不要用 —— 44.7% 的局
伤害为 0（A 8/23、B 13/24），中位数、秩相关、分位数全部退化。

三条要注意的：

1. **`|Δ| <= 2σ` 必须配 `n' = (2·sd/Δ)²` 一起报**，并代回自洽检查（`n'` 必须 > 当前对数）。
   只说「不显著」等于什么都没说：效应可能为零（该换指标），也可能样本不够（该补样本），
   两者的后续动作完全相反。
2. **`dmg` 系指标先报零值比例**。> 30% 直接弃用该指标。受击场就是 44.7%，`每次伤害项 -303.7%`
   是分母在两臂差 5 倍时的放大产物，不是真实差异。
3. **分层加权平均值恒等于全量均值**。本轮又写了一个恒真判据（S1：按档内样本数加权求各档 Δdmg
   的均值，实测「缩小 -0.0%」，两个数逐位相同）。这是 §34.10.1「`Z3` 恒真」的同一形状第二次 ——
   判据写出来先问「这个量能不能从别的量恒等推出来」。

脚本：`.tmp/h26b_second.py`（三项分解）、`.tmp/h26c_power.py`（分辨力 + 零值率）、
`.tmp/h26d_strat.py`（分层，含那个废判据）。文档见 `docs/BC_SCORE_FORENSICS.md` §41。
"""


def series_end(doc, pos, head):
    """从 pos 开始的一整段「同一个第X条」的结束位置。"""
    base = head.split(u"：")[0] + u"："
    pat = re.compile(u"\n### " + re.escape(base.rstrip(u"：")) + u"[^\n]*\n")
    nxt = doc.find(u"\n### ", pos + 1)
    end = len(doc)
    while nxt >= 0:
        seg_end = doc.find(u"\n", nxt + 1)
        title = doc[nxt + 1:seg_end if seg_end >= 0 else len(doc)]
        if title.startswith(base.rstrip(u"：")) or title.startswith(u"### 第四十一条"):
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
    bom = raw[:3] == b"\xef\xbb\xbf"
    lines = out.count(u"\n") + 1
    nq = out.count(u"?" * 2)
    checks = [u"### 第四十一条：", u"158 对", u"44.7%", u"2.12", u"缩小 -0.0%",
              u"h26c_power.py", u"104.8%"]
    bad = [c for c in checks if c not in out]
    print(u"[readme41] mode=%s 行数 %d 字符 %d BOM %s 问号 %d bad=%d"
          % (mode, lines, len(out), bom, nq, len(bad)))
    for c in bad:
        print(u"  MISS %s" % c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
