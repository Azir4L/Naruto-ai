# -*- coding: utf-8 -*-
"""给 README_DELIVER_LOCAL.md 追加第三十八条（订正 §34/§36/§37 三处口径）。

★ 幂等：anchor `### 第三十八条：` 存在则整段替换，否则追加。
★ 编码：utf-8 无 BOM + LF。PS 的 `Set-Content -Encoding UTF8` 会加 BOM，
   本项目已为此踩过四次坑（见 MEMORY 与 docs §33）。
"""
import io
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOC = os.path.join(ROOT, "README_DELIVER_LOCAL.md")
ANCHOR = "### 第三十八条："

BLOCK = u"""### 第三十八条：上面的 §34/§36/§37 三处口径都已订正 —— `cast` 的分母是局长

第三十八条是本章（README）最重要的一次订正，因为它同时改掉前面三条：

| 原结论 | 订正后 |
|---|---|
| §34/§36「79 维线上出招率低 2.90 pt」 | 配对 `+2.902 ± 1.239`（2σ 2.478）**成立**，但按局长分层后只剩 **`+0.48`**；逐局中位是 **`−0.217`**（符号相反）。**主体是局长分布，不是出招倾向。** |
| §37「受击场里 79 维活得更久 +53 拍」 | 受击场 `cast` 差 **`+14.56`** 分层后仍 **`+13.64`**（真差异）；但局长 `+53` 是 **`300` 上限的天花板效应** —— 配对均值只有 `−13.2` 拍、配对中位 `0`，`eA −53 / eB 0 / 合并 0` **不可复现**。 |
| §36「用 `cast` 判好坏」 | `cast` 必须先按局长分层，否则量到的是局长本身。 |

三条硬数字（都在 `.cap/h24_*.json`）：

```
① 三口径（木桩场 76 局 / 36 对）
   逐文件配对  Δ +2.902  se 1.239  2σ 2.478     ← §34 用的
   池化比值    Δ +2.032
   逐局中位    Δ −0.217                          ← 符号相反
   corr(局长, cast) = −0.478

② 局长混淆（木桩场）
   局长档 0-150 cast 差 +2.82 / 150-250 −0.13 / 250-301 +0.41
   池化 +2.03 → 分层 +0.48，缩小 76.2%
   → 同一局长档内两臂几乎相同，差全在"落在哪个档"

③ 受击场没有被混淆（29 局）
   池化 +14.56 → 分层 +13.64，只缩小 6.3%
   每档都是 +12~+21 pt → 这是真差异
```

★ 用这三条时注意四点：

1. **报率必须报分母**：`cast = 出招拍 / 局长`，而两臂局长不同（木桩场 79 维长 24 拍）。
   要么分层，要么把分母固定成时间窗。
2. **有上限的指标不能取中位数**：受击场 `--run 300` 让两臂中位都撞 300，中位差恒 0；
   某批分布一偏就跳到 53 拍。用配对均值或"打满率"代替。
3. **`max(1, cn)` 会把"按键量"退化成"局长度"**：这是第四次同形状的计量错误
   （前三次见 §31 / §33 / §34）。
4. **本轮在线结论仍然是"测不出来"**：受击场 `cast +14.56` 是真的，但它衡量的是
   "70 维更容易出招"，而不是"谁打得更好" —— 后者需要 `dmg_dealt` / 存活率，
   而这两项在 29 局上的 2σ 都覆盖了效应。
"""


def main():
    with io.open(DOC, "r", encoding="utf-8-sig") as f:
        doc = f.read().replace("\r\n", "\n")

    pos = doc.find(ANCHOR)
    if pos < 0:
        new = doc.rstrip() + "\n\n" + BLOCK
        mode = "append"
    else:
        new = doc[:pos].rstrip() + "\n\n" + BLOCK
        mode = "replace"

    with io.open(DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(new)

    with io.open(DOC, "r", encoding="utf-8-sig") as f:
        chk = f.read()
    CHECKS = [ANCHOR, "分层后只剩", "+0.48", "−0.217", "天花板效应",
              "76.2%", "6.3%", "−0.478", "max(1, cn)"]
    bad = [s for s in CHECKS if s not in chk]
    print("[r38] mode=%s  行数 %d  字符 %d  BOM %s  问号 %d" % (
        mode, chk.count("\n") + 1, len(chk), chk.startswith("\ufeff"),
        chk.count("??")))
    print("[r38] 自检 %d 项 bad=%d  %s" % (
        len(CHECKS), len(bad), "全部命中" if not bad else bad))
    return 0 if not bad else 1


if __name__ == "__main__":
    raise SystemExit(main())
