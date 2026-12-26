# 2026-11-14 进度速记（供下次接续）

## 环境
- `ADB=D:\leidian\LDPlayer14\adb.exe`、`SERIAL=emulator-5554`、`pid=2159`（长期未变）、`nrtact` 3107、`nrtread` 12835、forward 9701/9702/9703、纯 CPU。
- 项目根 `<PROJECT_ROOT>`。
- goal `goal-df2f6379-28a7-46f9-a432-e2c87ec51518` revision 21 / active / round 28/200。

## 本轮（round 27~28）核心结论
### 第 43 章：受击场 hp 侧别反了（已修复并接入自检）
- 根因：`models/hp_side.json` 把「会被我打掉血的那张表」标成 `self`，`hp_o` 读到的是**我方**血量，`dmg`/`hit` 恒 0。
- 活体证据：修复前连打 8 下，挂着 "self" 的表掉 `0.106412`、挂着 "opp" 的恒 1.0000 → 两张表反了；重探后 `d_opp 0.042290 / d_self 0.000000` → 正确。
- 离线反证：受击场 48 局累计木桩真实掉血（`hp_s`）**27.872** vs 日志 `dmg` **2.738**（差 10.2 倍）；原判「零伤害」的 18 局里 **18/18** 的木桩其实被打掉了血。
- 边界：木桩场（alt*）没反（`hp_s` 恒 1.0 占 100%），所以 §34/§38/§39/§41 的木桩场数字不用重算。
- 重算受击场（24 对）：`dmg_true +0.1683 ±0.0584（2σ 0.1169）★显著`、`cast +13.0225 ★`、`kill_true +0.2500 不显著`、`len −22.6250 不显著`。
- 结构性修复：新增 `runtime/hp_sanity.py`（`quick_check()` / `verify()` / `_approach()`），`runtime/autoplay.py` 每局 `P.summon_enemy()` 之后插入 `[hp] 侧别自检`（`n=2`，失败只 WARN）。冒烟已验证。

### 新增 `runtime/human_record.py`
真人手打记录器：抓 `/dev/input/event4` + `event7` 的 getevent 触摸流 + 只读状态线程（绝不调 `with_orbs=True`，避免三轮复位 tap 干扰用户操作）。落盘 jsonl，每行 flush。
- 自检通过：`touch=0 state=26`，`meta start` 与 `meta stop` 齐全，28 行。
- 当前后台 job `pwsh-939adcf55d0149dc` 正在跑 `--duration 900 --out .cap\human-1114.jsonl`（15 分钟），等用户开打。

### 落盘已完成
- `docs/BC_SCORE_FORENSICS.md` 追加第四十三章（`runtime/_ch43.md` + `runtime/_doc_ch43.py`，7857 行 / 276422 字符 / bad=0）。
- `README_DELIVER_LOCAL.md` 追加「第四十三条」（`runtime/_readme_ch43.py`，473 行 / 16544 字符）。
- `.cap/EVAL_1114.md` 追加第十三节（`.tmp/h29_eval43.py`，730 行 / 24394 字符）。

### 打包交付
- `dist/naruto-ai-deliver-20261114-2044.zip`（**2270 文件 / 93.8 MB**），`_chk_pack.py <zip>` → `bad=0`。
- `scripts/_chk_pack.py` 断言组 **234 组**（含第四十三章全部断言）。

## 协作方案（用户已确认长期生效，见 mnemon critical 记忆）
主模型 kimi-k3.1-pro 只规划/派活/验收；子代理 deepseek-v4.1-flash（WorkBuddy）干活，限额换 hy4free；所有第三方接入只走 WorkBuddy/ZCode 额度。子代理回传 ≤15 行结构化结果。派活工具：1~2 个独立任务用 subagent；≥3 个同类任务用 workflow；多写手用 spawn_teammate+team_task_*。验收主模型只跑断言不重跑实现。

## 当前待办
1. 等用户手打一把真人数据（后台记录器 `pwsh-939adcf55d0149dc` 在跑）。
2. 用户保存录像（可选，用于交叉验证）。
3. 用真人数据做 DAgger 风格纠偏（不再继续扩 obs）。
4. 下一步候选（按用户 m21017 的建议顺序）：元数据与一致性自检 → 重采受击场重判验收 → multi-head 动作空间 + 合法掩码 → DAgger 在线纠偏。

## 关键坑（别再踩）
- `--out ../data/x.npz` 写到 `<CLOUD_WORKSPACE>\data\`（上一级），不是 `naruto-ai\data\`。
- 含中文文件一律 `write` 工具或 Python `io.open(encoding="utf-8", newline="\n")`；禁 PS `Set-Content -Encoding UTF8`（BOM）/`-Encoding ascii`（中文变 ?）。
- 断言负号用 Unicode `−`(U+2212)。
- `_chk_pack.py` 必须带 zip 路径参数。
- `autopilot.py` 不存在，采集一律用 `runtime/autoplay.py`；工作目录在项目根时 `--bc-ckpt` 写 `ckpt/_h13c70_s0.pt`（不带 `../`）。
- `getevent -t` 输出格式：`[  12345.678901] /dev/input/event4: 0003 0035 00000320`（type/code/value 十六进制）。
- 当前不在训练场，`pos_live.read()` 可能 `pos_ok=False`，这是预期的。
