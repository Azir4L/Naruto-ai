# -*- coding: utf-8 -*-
"""第三十二章：同会话交替 —— 把「配对不成立」修掉，并给出所需样本量。

H31 的结论（§31.6）：在线 A/B 分辨不出两臂，根因是两臂从不共存于同一会话。
本章把它变成代码与可执行数字。

三个脚本：
    h31f_patch_alt.py   落地 `--bc-ckpt-alt` + `bc_arm` 列（8 处改动）
    h31g_paircheck.py   核对交替真的生效（ABAB）且两臂预测不同
    h31h_pairsize.py    用现有数据反事实估计「配对能省多少样本」
"""
import io
import os

CH = """## 三十二、把「配对不成立」修掉：同会话交替与它省下的 14.7 倍

### 32.0 三句话

第三十一章把在线 A/B 分辨不出两臂归因成「两臂从不共存于同一会话」，本章把它变成代码：`--bc-ckpt-alt` + 日志新列 `bc_arm`。

用现有 1232 局做反事实估计：**配对设计只需 39 对（78 局 ≈ 39 分钟），非配对设计需 575 局/臂（1150 局 ≈ 9.6 小时）—— 省 14.7 倍。**

再加一条：把局限制到 `n≥250`，会话内方差从 `19.384` 降到 `7.278`（0.38×），需要配对从 39 对降到 **15 对（≈15 分钟）**。

### 32.1 为什么必须改采集方式，而不是继续攒样本

`h31b` 把方差拆开：会话内 `var_within = 19.384`（sd 4.403，dof 999）｜会话均值 `var_between = 267.734`（sd 16.363，149 个 tag）→ **比值 13.81**。

非配对设计里，Δ 的 se² 必须含 `var_between`：

```
se²_unpaired ≈ 2·(var_within + var_between) / n_per_arm = 2·287.118/n
     要 2σ ≤ 2 pt  →  n ≥ 8·287.118/4 = 574 局/臂
```

配对设计里同一会话的两局共享会话效应，它相消：

```
se²_paired   ≈ 2·var_within / n_pairs = 2·19.384/n
     要 2σ ≤ 2 pt  →  n ≥ 8·19.384/4 = 39 对
```

→ **14.7 倍**。这解释了从第二十四章到第三十一章所有在线 A/B 为什么全部不显著 —— 不是效应不存在，是设计把 14 倍噪声塞进了分母。

### 32.2 落地：`--bc-ckpt-alt`

`runtime/autoplay.py` 八处改动（`.tmp/h31f_patch_alt.py` 一次性打）：

| # | 位置 | 改动 |
|---|---|---|
| 1 | 模块级（`:1110` 之后） | 新增 `_bc_ckpt_alt = None` + 20 行证据注释 |
| 2 | 每局准备块（`:3516`） | 新增 `_bc_arm` / `_bc_ckpt_cur`，`ep % 2 == 1` 时切到 alt |
| 3 | `BCActor(...)` 构造 | 用 `_bc_ckpt_cur` 而不是 `_bc_ckpt` |
| 4 | 启动打印 | 加 `ep=%d arm=%s`，让日志能直接看交替 |
| 5 | `_flush` 白名单 | 加 `"bc_arm": h.get("bc_arm")` |
| 6 | 每拍 dict | 加 `"bc_arm": _bc_arm` |
| 7 | CLI | `--bc-ckpt-alt` |
| 8 | `main()` | 赋值 + 奇数局数警告 |

设计上刻意不做的两件事：① 不改 `_bc_hist` 生命周期（它本来就每局重建，交替不会串历史）；② 折叠权重的侧车仍是 per-权重属性，两臂各自认领。

### 32.3 踩到一个新的静默失效（第 N 次同形状）

打完补丁第一次冒烟，四局全是 `arm=A ckpt=_h13c70`：

```
[bc] 并行记录已启用 ep=0 arm=A ckpt=_h13c70_s0.pt in_dim=70
[bc] 并行记录已启用 ep=1 arm=A ckpt=_h13c70_s0.pt in_dim=70
[bc] 并行记录已启用 ep=2 arm=A ckpt=_h13c70_s0.pt in_dim=70
[bc] 并行记录已启用 ep=3 arm=A ckpt=_h13c70_s0.pt in_dim=70
```

根因：`main()` 里 `global` 声明那一行漏了 `_bc_ckpt_alt`：

```python
global _bc_ckpt, BC_TAKEOVER, _BC_FOLDED, SS2_NO_BUSY, FIX_START     # ← 漏了 _bc_ckpt_alt
...
_bc_ckpt_alt = getattr(a, "bc_ckpt_alt", None) or None               # ← 这是局部变量！
```

模块级的 `_bc_ckpt_alt` 因此永远是 `None`，`run()` 里 `if _bc_ckpt and _bc_ckpt_alt:` 恒假。**补一行 `global` 就全好了**：

```
[bc] ★ 同会话交替：偶局 _h13c70_s0.pt / 奇局 _h13c79_s0.pt
[bc] 并行记录已启用 ep=0 arm=A ckpt=_h13c70_s0.pt in_dim=70
[bc] 并行记录已启用 ep=1 arm=B ckpt=_h13c79_s0.pt in_dim=79
[bc] 并行记录已启用 ep=2 arm=A ckpt=_h13c70_s0.pt in_dim=70
[bc] 并行记录已启用 ep=3 arm=B ckpt=_h13c79_s0.pt in_dim=79
```

**判据**：Python 里「在函数里给模块级名字赋值」与「读它」是两件事，`global` 漏一个名字不会报错、不会警告，只会让那个名字在模块层恒为初值。这与第十三章的 `prev_act` 无条件更新、第二十三章的 `_hmv_last` 跨文件不清零、第二十四章的 `if self.inject` 挡住自救 —— 全是同一形状：**一个让功能静默不生效的细节，从日志和产物里都看不出来**。

唯一的通用防线仍然是：**功能加完立刻用一个能反证的观测去验**（这次是「四局应该 ABAB」）。

### 32.4 核对：交替真的生效

`h31g_paircheck.py` 对两批日志各跑一遍：

```
=== teach-*-altchk2.jsonl ：4 局 ===
  ep0  arm=A  n=100  cast  7.00%  bc_act 100/100 唯一 9
  ep1  arm=B  n=100  cast 10.00%  bc_act 100/100 唯一 10
  ep2  arm=A  n=100  cast 24.00%  bc_act 100/100 唯一 11
  ep3  arm=B  n=100  cast 17.00%  bc_act 100/100 唯一 12
  [PASS] A1 bc_arm 列齐全且按局交替：ABAB
  [PASS] A2 两臂预测不同（A 唯一 15 / B 唯一 16）

=== teach-*-altchk.jsonl ：4 局（修复前那批，留作对照）===
  [FAIL] A1 bc_arm 列齐全且按局交替：AAAA
```

`bc_arm` 唯一值、`bc_act` 唯一值两栏都是独立判据 —— 前者证明开关通了，后者证明两臂真的在做不同的事（不是把同一个权重加载两次）。

### 32.5 需要多少对：39 对，限制局长后 15 对

`h31h_pairsize.py`（用现有 1232 局、149 个多局 tag）：

```
会话内 var_within  =   19.384  (sd 4.403, dof 999)
会话均值 var_between =  267.734  (sd 16.363, n_tag 149)
会话间/会话内 = 13.81

要分辨 2.0 pt（2σ 判据）：
  配对设计（同会话交替）  n_pairs   ≈ 39 对  = 78 局   ≈ 39 分钟
  非配对设计（历史做法）  n_per_arm ≈ 575 局/臂 = 1150 局 ≈ 9.6 小时
  省 14.7 倍

限制局长：
  局长>=150：var_within 14.565（0.75×）  n_pairs 需 30
  局长>=250：var_within  7.278（0.38×）  n_pairs 需 15   ← ≈15 分钟
```

判据 `[PASS] P1 配对省 >= 3 倍（14.7 倍）`｜`[FAIL] P2 配对不够`（P2 是「配对还不够、必须同时换场景」的判据，这里不成立说明配对**已经**够用）。

`n≥250` 那一行是新信息：会话内方差的 62% 来自短局。**短局（<250 拍）大多是被打断的激烈局，出招率天然偏高**，它们在同一会话内部制造了额外噪声。**以后跑在线 A/B 应当把 `--run` 设到 300 并只取 `n≥250` 的局**，样本量需求就从 39 对降到 15 对。

### 32.6 结论

1. **在线 A/B 的「样本量不够」这个诊断是错的**，正确诊断是「配对方式不成立」。改成同会话交替后，同一效应的样本量需求降 14.7 倍。
2. **`--bc-ckpt-alt` 已落地可用**，`bc_arm` 列让事后审计不依赖文件名猜（这是第十九章 19.20 那次数据污染的教训）。
3. **下一个可执行的实验**：`--run 300 --episodes 32`（16 对）的交替跑，取 `n≥250` 的局，预期 2σ ≈ 3 pt，足以判定 79 维 vs 70 维的在线差异 —— 从第二十四章起一直没做成的那个判定。
4. **`global` 漏名字是新的静默失效形态**：它比前几类更隐蔽（连打印分支都不会走），唯一防线是「加完功能立刻用一个能反证的观测去验」。

### 32.7 可复用结论

1. **配对设计的前提是两臂共享会话**；跨会话相减不是配对。
2. **方差分解（会话内 vs 会话均值）比样本量估算重要得多** —— 它直接告诉你 14 倍噪声藏在哪一层。
3. **短局是会话内方差的主源（62%）**，限制局长比增加样本便宜。
4. **`global` 漏名字必须靠观测验**，不是靠读代码。
5. **加功能时顺手加的「启动打印」是免费的验伪手段** —— 这次四行 `arm=A` 就是它暴露的。
"""


def main():
    here = os.path.dirname(os.path.abspath(__file__))
    root = os.path.dirname(here)
    doc = os.path.join(root, "docs", "BC_SCORE_FORENSICS.md")
    anchor = "\n## 三十二、"
    nxt = "\n## 三十三、"
    body = CH.strip("\n").rstrip() + "\n"
    s = io.open(doc, encoding="utf-8").read()
    pos = s.find(anchor)
    if pos >= 0:
        n2 = s.find(nxt, pos + 1)
        cut = s[:pos] if n2 < 0 else s[:n2]
        s = cut.rstrip() + "\n\n" + body
        mode = "replace"
    else:
        s = s.rstrip() + "\n\n" + body
        mode = "append"
    io.open(doc, "w", encoding="utf-8", newline="\n").write(s)

    chk = io.open(doc, encoding="utf-8").read()
    need = ["## 三十二、", "### 32.0 三句话", "### 32.1 为什么必须改采集方式",
            "### 32.2 落地", "### 32.3 踩到一个新的静默失效",
            "### 32.4 核对：交替真的生效", "### 32.5 需要多少对",
            "### 32.6 结论", "### 32.7 可复用结论",
            "19.384", "267.734", "13.81", "4.403", "16.363", "dof 999",
            "39 对", "575 局/臂", "1150 局", "14.7", "7.278", "14.565",
            "--bc-ckpt-alt", "bc_arm", "_bc_ckpt_alt", "ABAB", "AAAA",
            "global"]
    bad = [n for n in need if n not in chk]
    print("[doc32] mode=%s 行数 %d 字符 %d 连续问号 %d" % (
        mode, chk.count("\n") + 1, len(chk), chk.count("??")))
    if bad:
        print("[doc32] 缺 %d 项：%s" % (len(bad), bad))
        return 1
    print("[doc32] 自检 %d 项全部 OK" % len(need))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
