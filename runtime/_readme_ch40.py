# -*- coding: utf-8 -*-
"""把第四十条并进 README_DELIVER_LOCAL.md（anchor: `### 第四十条：`）。幂等。"""
import io
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
README = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
ANCHOR = u"### 第四十条："

BLOCK = u"""### 第四十条：在线 A/B 的口径已经写成代码（`runtime/ab_protocol.py`）

前面 §27/§34/§36/§38/§39 五次在线 A/B 出问题，每次都是同一个病：**报出来的数里混着一个没被控制的变量**。现在把口径固化成可执行的东西，直接跑：

```
py -u runtime/ab_protocol.py "teach-*-alt*.jsonl" --min-rows 100                # 木桩场
py -u runtime/ab_protocol.py "teach-*-eA.jsonl" "teach-*-eB.jsonl" --min-rows 100  # 受击场
py -u runtime/ab_protocol.py "<glob>" --min-rows 100 --json .cap/ab_x.json      # 存 json
```

它一次给出十条口径（P1~P10）与七条判据（D1~D7），不再需要现写分析脚本。三条必读：

1. **`Δ` 永远是 `A − B`，正 = A 更高**（`delta_expr()` 会把这句话打在第一行）。
2. **`arm → ckpt → in_dim` 从 `.cap/<tag>.log` 的启动行反解**——`bc_ckpt` / `in_dim` 从来没写进 `.jsonl`，只写在日志里。这些日志是 `Tee-Object` 写出的 **UTF-16LE**，用 utf-8 读会得到一堆 `\\x00` 夹字且不报错。
3. **有上限的量绝不能用中位数**。受击场两臂局长中位都是 300（`--run 300` 撞顶），但均值 A 252.3 / B 267.1，配对 `Δ −14.8 拍`。

### 第四十条订正：§37 的「受击场 +53 拍」不成立

24 对配对实测：

| 场景 | 配对局长 `Δ(A−B)` | 2σ | 同击杀状态内 |
|---|---|---|---|
| 木桩场 35 对 | −21.9 拍 | 20.2 ★ | **−7.9 拍（2σ 18.2）n 24** |
| 受击场 23 对 | −14.8 拍 | 37.6 | −14.8 拍（2σ 37.6）n 23 |

- 木桩场的「局长更长」**全是击杀速度的反面**（打死局中位 232 拍 / 未死局 300 拍），摘掉之后只剩 −7.9 拍不显著。
- 受击场那个「+53 拍」是 `--run 300` 的上限效应 + 8 对小样本；24 对下是 −14.8 拍、不显著（**方向与 §37 相反**）。
- 两个场景 `dmg_dealt` 方向一致（木桩 `+0.1269 (2σ 0.1200)` ★、受击 `+0.0270 (2σ 0.0376)`），都是 **70 维打得多**。

### 第四十条陷阱：`x or default` 把「打死」判成「没打到」

```python
# 错：hp_o == 0.0 是假值 → 被 or 吃成 1.0
float(r.get("hp_o", 1.0) or 1.0)
# 对：
v = r.get("hp_o")
return 1.0 if v is None else float(v)
```

所以 §39.5 里那句「剔除零伤害局后 Δ 从 +2.03 掉到 +0.81」**是错的**：那 25 局是把木桩打死了（`sum(dmg) ≈ 1 − 末值`），`+0.81` 是**剔掉打死局**的结果，不是剔零伤害局。修后零伤害局 **0 局**。

---

"""


def series_end(txt, pos):
    """从 pos（系列第一条标题的起点）向后找第一个不属于本系列的 ### 标题。

    ★ 这个 BLOCK 有**三个** `### ` 标题都属于「第四十条」系列
    （`### 第四十条：` / `### 第四十条订正：` / `### 第四十条陷阱：`）。
    用「到下一个 ### 为止」当边界，只截掉第一条，后面两条会被重复追加。
    正确做法是跳过所有以「第四十条」开头的标题。
    """
    i = pos
    while True:
        j = txt.find(u"\n### ", i + 1)
        if j < 0:
            return len(txt)
        if not txt[j + 1:].startswith(u"### 第四十条"):
            return j
        i = j


def main():
    if not os.path.isfile(README):
        print(u"[readme40] 缺 %s" % README)
        return 2
    txt = io.open(README, "r", encoding="utf-8").read()
    pos = txt.find(ANCHOR)
    if pos < 0:
        out = txt.rstrip() + u"\n\n" + BLOCK.rstrip() + u"\n"
        mode = u"append"
    else:
        end = series_end(txt, pos)
        out = txt[:pos].rstrip() + u"\n\n" + BLOCK.rstrip() + u"\n"
        if end < len(txt):
            out += u"\n" + txt[end:].lstrip(u"\n")
        mode = u"replace"
    if out.startswith(u"\ufeff"):
        out = out.lstrip(u"\ufeff")
    io.open(README, "w", encoding="utf-8", newline="\n").write(out)

    t = io.open(README, "r", encoding="utf-8").read()
    checks = [
        u"### 第四十条：", u"### 第四十条订正", u"### 第四十条陷阱",
        u"ab_protocol.py", u"UTF-16LE", u"−21.9", u"−7.9", u"−14.8",
        u"+0.1269", u"0.1200", u"+0.0270", u"252.3", u"267.1",
        u"x or default", u"sum(dmg)", u"delta_expr",
    ]
    bad = [s for s in checks if s not in t]
    n = t.count(ANCHOR)
    if n != 1:
        bad.append(u"anchor %d 次" % n)
    print(u"[readme40] mode=%s 行数 %d 字符 %d 自检 %d bad=%d BOM %s"
          % (mode, t.count(u"\n") + 1, len(t), len(checks), len(bad),
             t.startswith(u"\ufeff")))
    for s in bad:
        print(u"  MISS %s" % s)
    return 0 if not bad else 4


if __name__ == "__main__":
    raise SystemExit(main())
