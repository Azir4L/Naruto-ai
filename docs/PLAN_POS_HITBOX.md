# PLAN：把「位置 + 判定框」做成可用的内存读数（一步步来）

目标：在训练场把 `self/opp` 世界坐标与 9 个技能槽位的判定范围全部读成内存数值，
接进 `dashboard.py` 实时面板，再回到实战复用。

涉及文件：
- `naruto-ai/device/nrtact.c`（`do_move` / `do_aim` / `setstick` / `do_index`）
- `naruto-ai/device/nrtunity.c`（`collect` / `looks_like_transform` / `--arena` 包围盒）
- `naruto-ai/runtime/pos_mem.py`（`locate` / `locate_battle` / `_irregular` / `read`）
- `naruto-ai/runtime/htable.py`（fighter table ↔ self/opp 归属）
- `naruto-ai/runtime/range_cal2.py`（技能范围实测）
- `naruto-ai/runtime/dashboard.py`（实时面板）

---

## 步骤 1：判定 `move` 到底有没有让角色位移

动作：静置两帧取噪声基线 → `move 2` 再取帧 → 对比；再对照「HUD 按钮 tap 有效」做阳性对照。
验收：`move` 帧差 ≥ idle 噪声 × 3 判定「移动有效」，否则判定「移动失效」并把两个数字写进本文件。

## 步骤 2：修注入（若步骤 1 判定失效）

动作：按顺序试 a) `setstick` 重新标定摇杆中心/半径并扫 4 个候选 b) `reset` 清槽位后单次 `move`
c) 改「先 down 中心→等 60ms→move 到目标→保持 800ms」时序 d) 用 `rawdown/rawmove/rawup` 直接发原生坐标。
验收：`pos_mem.pos_of()` 对同一地址做「E→W→E」时 x 依次 +/−/+，y 变化 < 0.05。

## 步骤 3：重新定位 self / opp Transform

动作：复位 → 快照 A → `move 2` → 快照 B → `move 6` → 快照 C；
判据：`dx1*dx2<0`、`|dx|≥0.8`、`|dy|≤0.2`、`|dz|≤0.6`、非网格坐标（`_irregular≥2`）。
验收：打印 `self_t`，再做 E/W/E 三次位移方向正确；`opp_t` 用「改变敌人位置」判定，传送后距 self < 1.2 身位。

## 步骤 4：用 fighter table 反查交叉验证

动作：读 self/opp 的 fighter table（`hp_field.json` 的 `self_cur-0x18`、`opp_cur-0x18`），
在 `0x4000` 字节范围内扫指向 Transform 的 u64 指针。
验收：两侧各至少命中 1 个指针，且指向的 pos 与步骤 3 的结果误差 < 0.5 身位。

## 步骤 5：标定 9 个技能槽位的判定范围

9 槽位 = 普攻 / 技能一 / 技能二 / 技能三（奥义）/ 密卷 / 通灵 / 替身 / 子技能 1 / 子技能 2。
动作：用 `range_cal2.walk_to()` 在每个距离档（0.4→4.0，步长 0.2）放一次，读内存血量判定命中；
同一槽位至少在 2 个方向（正面 / 侧向）各扫一遍，区分「圆形 AOE」与「前方矩形」。
验收：`models/range_cal.json` 里每个槽位都有 `max_hit` + `min_miss`，且正面/侧向的差异能说明形状。

## 步骤 6：接进实时面板

动作：`dashboard.py` 增加「判定框」区块（双方各自的 9 槽位 + 当前距离是否在框内高亮）。
验收：`http://127.0.0.1:8770` 打开后 `hp`、`坐标`、`距离`、`9 槽位在框内/外` 都有值且随角色移动实时变化；
`/api/state` 里 `pos_ok=true`、`hitbox_ok=true`。

---

## 已完成（历史证据）

- 血量内存定位：`fighter_table + 0x18(cur) / +0x20(max)`，满血 3105960，读速 712 Hz。
- 奥义点内存定位：`mem = orbs + 5`，`orb_mem.get()` 0.44 ms。
- 技能 CD 形态：就绪 = `100.0` 哨兵，按下 = 满 CD 秒数，每秒 −1，归零后回 100。
- 实战 HUD 两条血条同色 → 必须走 `htable.read_pair()`（已验证 `(1.0, 0.0)` 正确）。
