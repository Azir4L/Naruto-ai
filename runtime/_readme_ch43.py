# -*- coding: utf-8 -*-
"""把「第四十三条」写进 README_DELIVER_LOCAL.md（幂等）。"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PATH = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
HEAD = u"### 第四十三条："
BODY = u"""### 第四十三条：受击场 hp 侧别反了 —— 旧命中率作废，已加 `hp_sanity`

第四十二章判「受击场命中率中位 2.3%/0.0%、零命中 34.8%/54.2%」是**读数问题**，
不是模型打不中。`models/hp_side.json` 把「会被我打掉血的那张表」标成了 `self`，
于是 `hp_o` 读到的是**我方**血量，`dmg`/`hit` 恒 0（`autoplay.py:4076` 起 dmg 全由 hp_o 差分算）。

**活体证据**（连打 8 下木桩）：

```
修复前  self=0x7c58f6a5a840  opp=0x7c58f6566b00
        挂着 "self" 的表掉了 0.106412，挂着 "opp" 的恒 1.0000  → 两张表反了
重探后  self=0x7c58f6566b00  opp=0x7c58f6a5a840
        再打 8 下：opp 掉 0.081993、self 掉 0.000000  → 正确
```

**离线反证**（受击场 48 局）：

- 原判「零伤害」的 18 局里 **18/18 = 100%** 的木桩其实被打掉了血（`hp_s` 末值 <0.999）
- 全 48 局累计：木桩真实掉血（`hp_s`）**27.872** vs 日志 `dmg` **2.738**（差 **10.2 倍**）
- 有木桩伤害的局 **48/48 = 100%**

**边界**：木桩场（alt*）没反（`hp_s` 恒 1.0 占 100%），所以 §34/§38/§39/§41 的木桩场数字不用重算。

**重算受击场后**（24 对，Δ = A(70维) − B(79维)，正 = 70 维更高）：

| 指标 | Δ | 2σ | 判定 |
|---|---|---|---|
| `dmg_true`（木桩真实掉血） | +0.1683 | 0.1169 | ★显著，70 维打得更狠 |
| `dmg_log`（旧列，其实是 dmg_taken） | +0.0281 | 0.0360 | 不显著 |
| `cast` | +13.0225 | 3.9052 | ★显著 |
| 局长 | −22.6250 | 39.2456 | 不显著 |
| `kill_true` | +0.2500 | 0.2758 | 不显著 |

所以 §37「受击场 79 维更适合」、§41「每次伤害项」的措辞要改：旧 `dmg` 列记的是
**我方掉血**，不是木桩掉血。

**结构性修复**：新增 `runtime/hp_sanity.py`，并在 `autoplay.run()` 每局准备块
`P.summon_enemy()` 之后插入自检（`n=2`，失败只 WARN 不中止）。冒烟已验证：
`[hp] 侧别自检: 侧别正确（opp 掉了 0.038179，self 掉了 0.000000）`。

三条要注意：

1. **判「读数失效」不能只看「读数恒定」** —— 要主动制造一个变化（连打 8 下）再看动不动。
2. **self/opp 成对指针必须每次都验侧别**，不能只验「存在」。
3. **受击场需要重新采集**才能重判命中率；旧日志只能用 `hp_s` 重算伤害，不能换算命中率。

脚本：`runtime/hp_sanity.py`、`.tmp/h29_hit_test.py`、`.tmp/h29_reprobe.py`、
`.tmp/h29_swapped.py`、`.tmp/h29_hpfix_recompute.py`、`.tmp/h29_scene_swap.py`、
`.tmp/h29_patch_hpsanity.py`。文档见 `docs/BC_SCORE_FORENSICS.md` §43。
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
    checks = [u"### 第四十三条：", u"0.106412", u"27.872", u"10.2 倍",
              u"hp_sanity.py", u"h29_scene_swap.py", u"dmg_true"]
    bad = [c for c in checks if c not in out]
    print(u"[readme43] mode=%s 行数 %d 字符 %d BOM %s 问号 %d bad=%d"
          % (mode, out.count(u"\n") + 1, len(out),
             raw[:3] == b"\xef\xbb\xbf", out.count(u"?" * 2), len(bad)))
    for c in bad:
        print(u"  MISS %s" % c)
    return 1 if bad else 0


if __name__ == "__main__":
    raise SystemExit(main())
