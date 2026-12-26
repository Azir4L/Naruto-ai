# -*- coding: utf-8 -*-
"""把 README 第三十九条整段换成含「falsy 陷阱 + 打死率」的定稿版（幂等）。

v2：补回「样本量公式」小节（92 对 / 自相矛盾）与受击场 `−22.6` 的原文。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
ANCHOR = u"### 第三十九条："

BLOCK = u"""### 第三十九条：`cast` 的差 94% 来自技能；以及一个 falsy 陷阱造出假的「零伤害局」

三件事，都是这轮才查清的：

**① 第三十八条说「cast 差的大部分是平 A 补键」—— 这句错了，已撤回。**
把 `cast` 拆成 `attack`（平 A 行）与 `skill`（技能行），受击场 48 局 / 24 对：

```
attack   Δ  +0.302  se 0.154  2σ 0.309   不显著   占 2.3%
skill    Δ +12.721  se 1.941  2σ 3.881   ★         占 94%
surplus  Δ  +2.803  se 1.904  2σ 3.808   不显著   占 21.5%
```

70 维比 79 维多放 **12.7 个百分点**的技能（15.22% vs 2.83%，5.4 倍）。
79 维是真的在压技能，不是用平 A 凑次数。这与 §37「空放有后摇代价 → 少放技能
就不挨打」完全一致。

**② 「木桩场 33% 的局一点伤害都没造成」是假的，是我的 falsy 陷阱。**

```python
return float(r.get("hp_o", 1.0) or 1.0)   # hp_o == 0.0 -> 1.0
```

`hp_o` 恰好 `0.0`（把木桩打死）时被算成 `1.0`（没打到），于是报出「零伤害 25/76 = 33%」。
实测那 25 局全部 `hp_o 1.000 → 0.000` 单调下降、中途值 159~245 个、
`sum(dmg) 0.9884~0.9964 ≈ 1−末值` → **是把木桩打死了**。修掉后零伤害局 **0 局**。

**③ 顺手得到本项目第一个显著的在线判据：打死率。**

```
木桩场 76 局 / 36 对
  A（70 维）打死 16/40 = 40%     B（79 维）打死 9/36 = 25%
  配对 Δ +0.194  se 0.087  2σ 0.175  正对 9 / 负对 2   ★
```

这个指标方差小是因为差异集中（36 对里只有 11 对产生差异），不像 `cast`/局长那样
每一对都在抖。**木桩场以后报打死率，不报 `cast`。**

**④ 样本量公式也写错过一次。** `need = (2*se/TARGET)^2` 把 `se` 当常数，而 `se` 随
`√n` 收缩：`se 20.3` 代进去得「需 5 对」，而当时已有 20 对且不显著 —— **4 < 20
自相矛盾**，脚本照跑不报错。正确是 `n' = (2*sd/TARGET)^2`、`sd = se*sqrt(n)` =
96.1 拍 → **需 92 对，现 24，缺 68**。
★ 免费自检：把 `n'` 代回，它必须落在「当前不显著」那一侧。

受击场「79 维活得更久」的最终状态：两个批次配对均值 `−21.4` / `−23.2`（差 1.8 拍，
从 25 局补到 32 局只把合并值从 `−22.2` 动到 `−22.6`），`sd(长度差) 96.1`、
`2σ 39.2` → **方向与量级稳、按预先约定不显著，只报「还缺 68 对」**（防 p-hacking）。

★ 用这条改动时注意四点：

1. **平 A 与技能必须分开报**：`cast` 一个数会把「补键」和「多决策」混在一起。
2. **`x or default` 在数值判据里是陷阱**：`0` 是合法值，用 `x is None` 分开判。
3. **有上限的量（`--run 300`）不能用中位数**：两臂 70% 的局撞 300，中位差恒 0。
4. **多种剔除口径给出同向但差 4 倍的数不是「互相印证」**：`+2.03`（全部局）/
   `+0.81`（剔掉打死局）/ `+0.48`（局长分层）—— 只有分层那个控制了混淆变量。
"""


def main():
    doc = io.open(DOC, "r", encoding="utf-8-sig").read().replace("\r\n", "\n")
    pos = doc.find(ANCHOR)
    if pos < 0:
        new = doc.rstrip() + "\n\n" + BLOCK
        mode = "append"
    else:
        new = doc[:pos].rstrip() + "\n\n" + BLOCK
        mode = "replace"
    io.open(DOC, "w", encoding="utf-8", newline="\n").write(new)

    chk = io.open(DOC, "r", encoding="utf-8-sig").read()
    CHECKS = [ANCHOR, "94%", "+12.721", "24 对", "92 对", "96.1", "5.4 倍",
              "自相矛盾", "\u221222.6", "2\u03c3 39.2", "+0.194",
              "2\u03c3 0.175", "or 1.0", "+0.81", "+0.48", "0.9884"]
    bad = [s for s in CHECKS if s not in chk]
    print("[r39] mode=%s  行数 %d  字符 %d  BOM %s  问号 %d" % (
        mode, chk.count("\n") + 1, len(chk), chk.startswith("\ufeff"),
        chk.count("??")))
    print("[r39] 自检 %d 项 bad=%d %s" % (
        len(CHECKS), len(bad), "全部命中" if not bad else bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
