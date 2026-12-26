# -*- coding: utf-8 -*-
"""build_bc_atk —— 只保留「攻击决策」样本的 BC 数据集。

## 为什么要把移动样本剔掉

2026-11-05 实测：`teach-1105-165824-long2.jsonl` 10846 步里 **93% 是移动动作**
（`move_0..7` = 12845/13872）。而移动方向不是状态决定的：
`act_once()` 的 `pick_dir()` 会在 `dir_toward()` 的基础上按 `_side` 旋转绕行、
按 `_bad` 跳过被墙卡住的方向、按距离课程决定朝/背敌人走 —— 这些都是
**采集器的探索噪声**，同一个状态下它会发出 8 个不同方向。

结果：BC 训 13872 个样本，`val_acc=0.222` 而多数类基线是 0.360 —— **不如瞎猜**。
（移动动作本身占多数类，且标签与状态无关，把攻击那部分可学信号也稀释掉了。）

## 真正由状态决定的是「攻击决策」

同一份日志按 `aname` 丢移动后：`MI = H(action) − H(action|距离桶) = 1.190 bit`，
距离桶内猜多数类的 acc 上限 0.663 —— 这些样本是学得动的。

## 取舍

最终的 agent 本来就是「规则走位 + 学习选招」：
走位用 `dir_toward` 这类几何规则（可靠、可解释），
选招才需要模型。所以 BC 只在攻击样本上训是对的分工，不是取巧。

用法：
    py build_bc_atk.py --glob "*1105-*.jsonl" --out ../data/bc_atk_1105.npz
"""
import argparse
import glob
import io
import json
import os
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
CAP = os.path.join(HERE, "..", ".cap")
# ★ 2026-11-08：obs_ext 在 runtime/ 下，训练脚本的 cwd 是 train/，
#   直接 import 会 ModuleNotFoundError（扩展维统计就静默变成「失败」）。
_SYS_RUNTIME = os.path.join(HERE, "..", "runtime")
if _SYS_RUNTIME not in sys.path:
    sys.path.insert(0, _SYS_RUNTIME)
import obs_sub as OS            # 子技能/派生技 8 维（obs35 -> 43），2026-12-13

MOVE = set(range(0, 9))          # 0..7 八向 + 8 still
ATTACK = set([9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21])
STATE_DIM = 24
NUM_ACT = 22

# ── 动作族（--hist-coarse 用，2026-11-11）
# 依据：这些动作共享同一套资源/后摇，网络不需要分辨「具体是第几段连招」
# 就能决定「该不该继续打」；把 27 类压成 9 类后每格样本数 ×13。
FAM_OF = {}
for _a in (9, 17, 18, 19, 20, 21, 25, 26):
    FAM_OF[_a] = 0      # 普攻 / 连段 / 长按普攻：同一套普攻资源
for _a in (12, 22, 23, 24):
    FAM_OF[_a] = 1      # 奥义族
FAM_OF[10] = 2          # 一技能
FAM_OF[11] = 3          # 二技能
FAM_OF[13] = 4          # 替身
FAM_OF[14] = 5          # extra
FAM_OF[15] = 6          # 通灵
FAM_OF[16] = 7          # 秘卷
NFAM = 9                # 8 个真族 + 1 个哑位（未按键/越界）


def _fam(a):
    try:
        return FAM_OF.get(int(a), NFAM - 1)
    except Exception:
        return NFAM - 1


HC_DIM = 2 + 2 * NFAM   # same_as_prev + gap + prev_family(9) + prev2_family(9)

# ── 终局奖励归一化（2026-11-09）
# 历史批次用旧尺度 R_WIN=±200 记；nrt_env 已改成 ±20。
# 阈值 20 的依据：实测单步 reward 的 99% 分位只有 16.94，
# 只有「击杀那一拍」会到 204~229 —— 故 |r| > 20 一定是终局项。
TERM_R_CLIP = 20.0
TERM_R_NEW = 20.0

# ── `--bc-takeover` 的批次 tag（模块级，2026-11-13 从 main() 里提出来）
# 提到模块级是为了让别的脚本能 `from build_bc_atk import TAKEOVER_TAGS`
# 复用同一份名单 —— 名单有两处副本的话，迟早只改一处。
# 用它的地方：`prog/cd_takeover_check.py`（按接管/专家拆 CD 位违规）。
#   ★ 2026-11-14（第三十二章 d）：`"fold1"` 已从名单删除 —— 它是假阳性。
#   `.tmp/h32d_fold1.py` 实测 `teach-1112-212226-fold1.jsonl`：`bc_act` 全 None
#   （BCActor 没加载，那批是 `--fold-actions` 的对照跑，没开接管），260 行的
#   `action` 全是专家决策（出招率 13.8%，与 h4c 15.2% / duel1 15.3% 一档）。
#   它一直被挡在训练集外，属于「名单不准」的第二种错法（误杀）。
TAKEOVER_TAGS = ("take1", "take2", "take3", "take4", "take5", "take6",
                 "fold2", "base2", "probe2",
                 "v15t1", "v15duel", "hsA", "hsB",
                 "abA", "abB", "dmA", "dmB",
                 # ── 2026-11-14（第二十四章之后）补登：本轮上线 A/B 自己造的批次
                 #   起因：`.tmp/h15_takeover_audit.py` 按**日志指纹**
                 #   （`action[t] == bc_act[t-1]` 的错位一致率，专家 0.0~3.9%
                 #   vs 接管 96~99.7%）扫了全部 235 个 tag，判定 44 个是接管跑，
                 #   其中 21 个没进名单。最危险的是 `c79*` / `c70*` ——
                 #   它们就是第二十三章/二十四章那两个上线对照臂，
                 #   任何 `--glob "*1113-*"` 或 `"*1114-*"` 都会把网络自己的
                 #   决策当成专家标签吃进训练集（19.20 那次事故的同一形状）。
                 #   `v18nfatk*` / `v18ssatk*` 同理：名字里带 v18nf，但内容是接管。
                 #   ★ 匹配用的是子串（见下 `any(t in basename)`），所以写前缀
                 #   "c70"/"c79" 就覆盖 c70d/c70e/c70e2…c79t3 共 15 个 tag。
                 "c70", "c79", "v18nfatk", "v18ssatk",
                 # ★ 2026-11-14（第三十二章 g）：自查发现 `altA` 漏登记。
                 #   它和 altchk/altchk2 都是同会话交替批次的产物
                 #   （`--bc-ckpt` + `--bc-ckpt-alt` + `--bc-takeover`），
                 #   `action` 全是网络 argmax。它们跑在 `bc_src` 补丁（15:53）
                 #   之前（15:43），日志里没有 `bc_src` 列 → 内容判据返回 None
                 #   → 走名单兜底 → 名单里没有 `alt` 就会被当专家保留。
                 #   证据：`.tmp/h32g_check.py` 的 L1 行曾打印
                 #   「teach-1114-154300-altA.jsonl verdict=None 名单=False → 保留」。
                 #   加前缀 "alt" 覆盖 altA/altchk/altchk2 三个。
                 "alt")


# ── 内容判据：直接读日志的 `bc_src` 列判这一批是不是接管跑
#   ★ 2026-11-14（第三十二章 e）：这是 `TAKEOVER_TAGS` 名单的结构性替代。
#   判据的来源：`runtime/autoplay.py` 现在每拍写 `bc_src`
#   （"bc"=网络 argmax 覆盖了专家 / "exp"=专家决策 / None=没开 --bc-ckpt）。
#   名单永远追不上（c79*/c70* 漏过十几批），而且会误杀
#   （`fold1` 的 `bc_act` 全 None，是纯专家数据 —— 见 `.tmp/h32d_fold1.py`）。
#   名单保留只有一个用途：**老日志没有这一列**时兜底。
PROBE_ROWS = 400


def file_is_takeover(path, probe_rows=PROBE_ROWS):
    """返回 True=接管 / False=专家 / None=判断不了（老日志，交给名单）。

    只看前 `probe_rows` 行：`bc_src` 是按拍写的，接管批次里第一个
    接管拍通常出现在开头几行；反过来专家批次永远不会有 "bc"。
    所以两个方向的误判率都极低，成本是多读 400 行。
    """
    try:
        with io.open(path, encoding="utf-8") as f:
            saw_col = False
            for i, ln in enumerate(f):
                if i >= probe_rows:
                    break
                ln = ln.strip()
                if not ln:
                    continue
                try:
                    r = json.loads(ln)
                except Exception:
                    continue
                if "bc_src" not in r:
                    continue
                saw_col = True
                if r.get("bc_src") == "bc":
                    return True
            return False if saw_col else None
    except Exception:
        return None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--glob", default="*1105-*.jsonl")
    # ★ 2026-11-13（第二十一章之后）：`--files` 用一份**显式清单**建集。
    #   起因：`--glob` 的语义随目录内容变化 —— v18nf 是 110 个文件、19.5 万拍，
    #   但没人记下当时用的 glob；事后想复现时 `--glob "*11*"` 命中 245 个、
    #   `--glob "*1112-*"` 又是另一批，换句话说 **v18nf 这个基线不可复现**。
    #   要做严格配对的 A/B（比如 nl42 vs nl70），两份数据必须吃**逐字相同**的
    #   文件集，靠 glob 撞是不可靠的。`--files` 接受一个文本文件，每行一个文件名
    #   （`#` 开头为注释），只取 `.cap/` 下的这些文件。
    ap.add_argument("--files", default="",
                    help="★ 显式文件名清单（每行一个），优先于 --glob。"
                         "用于复现历史基线、或保证 A/B 两组吃同一批文件")
    ap.add_argument("--out", default=os.path.join(HERE, "..", "data", "bc_atk_1105.npz"))
    ap.add_argument("--only", default="",
                    help="★ 只保留文件名匹配这些子串的文件（逗号分隔）。"
                         "用于构造**同文件集**的 obs34/obs35 受控对照 —— "
                         "否则 obs35 会因老文件缺字段而少一批样本，"
                         "两组样本数不同就没法归因到底是「多了替身就绪位」"
                         "还是「少了样本」带来的差异")
    ap.add_argument("--exclude", default="",
                    help="★ 排除匹配这些子串的文件（逗号分隔）。用于做「剔除脏批次」"
                         "的受控对照：如 --exclude day11,day9 只留干净批次")
    ap.add_argument("--keep-still", action="store_true",
                    help="保留 still（默认丢，它是走位的填充帧，不是决策）")
    # ★ 2026-12-13 14:3x（STATE §42.8）：实战链路「假活」帧过滤。
    #   退局/掉线后 pm 不一定读 0：实测 pos 变 [31329.77, 31329.77, 0]、self CD 只剩
    #   scroll/summon 两槽、hp 直接 0、frame 冻结 0 —— 这些拍是假数据，标签对齐到
    #   静止画面。human_teach（14:2x 起）每行写 live_ok/live_why；
    #   **老文件没有这个键时按 True 处理**，所以默认行为对旧语料完全不变。
    ap.add_argument("--keep-bad-live", action="store_true",
                    help="保留 live_ok=False 的假活帧（默认丢）。只用于复现/对比实验")
    # ★★ 2026-11-12 深夜（第 6 轮）：新增 `--keep-move`。
    #   动机来自 BC 接管实测（`docs/BC_SCORE_FORENSICS.md` §15.11/15.12）：
    #   接管跑 10 局只出现 **10 次 move_6（1.3%）** —— 因为默认口径把 0..7 全丢了，
    #   网络连学的机会都没有。后果是 `--enemy-atk` 下距离压不下来
    #   （dist 中位 3.30 vs 专家 1.34），命中率只有 10.6%。
    #   打开后动作空间从 18 类涨到 27 类（0..7 + 8 + 9..26），类别更稀但
    #   网络至少有机会学会「拉开/贴近」。判据：接管跑里 move_* 占比显著上升，
    #   且 `--enemy-atk` 下 dist 中位下降。
    ap.add_argument("--keep-move", action="store_true",
                    help="保留 0..7 八向走位（默认丢）。接管评估需要它，"
                         "否则网络永远学不会调整距离（见 docs/BC_SCORE_FORENSICS.md §15）")
    # ★ 2026-11-06：obs34 = 原 24 维 + 10 个「这招 CD 好了没」的 0/1 位。
    #   动机是信息论实测（62 个日志 / 12167 攻击样本）：
    #     H(a|dist桶)=2.834  MI 0.346；再加 CD 就绪集 → H=1.662  MI 1.518（4.4 倍）
    #     留出 acc：0.254（只按距离）→ 0.504（加 CD）
    #   原 24 维里**没有任何一维**携带 CD 状态，于是同一个观测同时对应
    #   「出招」和「走位」两种标签 —— 这才是 BC 一直卡在 0.3~0.4 的根因。
    ap.add_argument("--use-obs34", action="store_true",
                    help="用日志的 obs34（24+10 CD 就绪位）替代 obs")
    # ★ 2026-11-06 新增：obs35 = obs34 + 1 位「现在能不能替身」。
    #   为什么替身必须单独一位而不是并进那 10 个 CD 位：那 10 位的语义是
    #   「CD 好了就可以选它打」，替身是「正在挨打 + CD 好了 + 有奥义点」才放
    #   的反应技（用户 m33044 规则 + `runtime/sub_reactive.py` 实测）。语义不同。
    #   注意：只有 `teach-1106-18*`（sub2/sub3）之后的日志才有 obs35 字段。
    ap.add_argument("--use-obs35", action="store_true",
                    help="用日志的 obs35（24+10 CD 位+1 替身就绪位）替代 obs")
    # ★★ 2026-12-13 23:4x（用户 m10809「把子技能也加进观测维度里去」）：
    #   obs43 = obs35 ++ 子技能/派生技 8 维（runtime/obs_sub.py）。
    #   为什么不只加「sub2 就绪位」：实测 11 局 18,613 拍里 cds.sub2 的 total 恒 0、
    #   ready 恒 True，单局 0 次翻转 —— 单加一位等于加一列常量（违反
    #   skills/naruto-ai-obs-contract-repair 的活性判据）。
    #   真正有判别力的是**派生窗口**：二技能是否在 CD + 手上有没有奥义点。
    #   8 维组合实测 8,031 个唯一行（43.1%），全 0 拍只占 4.2%。
    #   全部从日志 cds/cdo/orb 现算，**不需要重采、不需要动采集器**。
    ap.add_argument("--use-obs-sub", action="store_true",
                    help="obs35 ++ 子技能/派生技 8 维（s/o 各 sub2_rdy, "
                         "sk2_cool, sk2_el, sub_win）→ 43 维")
    # ★ 2026-11-08：把训练链接到 obs40 / obs42，此前它们只在日志里躺着，
    #   训练链根本读不到（`--dim` 只有 24/34/35）—— 等于 obs_ext 写出来的
    #   六个扩展维（对手保护值/我方贴墙/我方半场/我方中场/我方状态/对手贴墙）
    #   和空气两维（对手离地高度/浮空倒地等级）从没进过任何模型。
    #   obs40 = obs34 + 6 扩展维，obs42 = obs40 + 空气两维（见 runtime/obs_ext.py）。
    #   注意 dim 是**逐级超集**，所以 --use-obs42 同时置位 obs40/34。
    ap.add_argument("--use-obs40", action="store_true",
                    help="用日志的 obs40（34 + 6 扩展维）替代 obs")
    ap.add_argument("--use-obs42", action="store_true",
                    help="用日志的 obs42（40 + 对手高度/浮空等级两维）替代 obs")
    # ★★ 2026-11-12 深夜（第 8 轮）：obs50 = obs42 + 8 个**纯派生态**。
    #   动机来自用户提问「观测里有没有对手的攻击 / 对手无敌」——
    #   审计结论（`prog/audit_invinc.py`）：obs42 **没有任何一维描述对手的动作状态**，
    #   而官方 `FighterState.can_be_hit#15 / is_free#17 / protection_level#58`
    #   只在实战 blob 里有，训练场读不到（`models/nn/fs_235831.jsonl` 里
    #   can_be_hit 1136 帧全 True，连标定都做不了）。
    #   所以退一步，用**日志里现成就能算**的一批量：
    #     42    under_attack       我方最近 8 拍内掉过血
    #                              （实测：该窗口内射程命中率 8.6% vs 安全窗口 13.1%）
    #     43-48 in_reach[0..5]     6 个主招此刻是否在射程内（REACH_CAP 口径）
    #     49    opp_recently_hit   对手最近 8 拍内掉过血（我刚打中 → 可接续）
    #   好处：**不需要重采**，全部从 `loc.dist` / `hp_s` / `hp_o` 现算，
    #   v9/v13 等既有日志都能转成 obs50。
    ap.add_argument("--use-obs50", action="store_true",
                    help="obs42 + 8 个派生态（under_attack / 6 个射程就绪位 / "
                         "opp_recently_hit）")
    # ★ 2026-12-12：obs44 = obs34 + **对手** 10 个 CD 就绪位（runtime/obs_opp.py）。
    #   动机来自用户 m16187：「对手的 CD 还是很有必要的，不然 ai 怎么决策下一步
    #   该干什么呢？」—— 此前 obs34 的 10 位全是 self 侧，obs42 也没有任何一维
    #   描述对手能不能出招，网络只能看「对手血量」反推。
    #   注意它**不是** obs42 的超集（obs42 = obs40 + 空气两维），是独立的第四档。
    ap.add_argument("--use-obs44", action="store_true",
                    help="用日志的 obs44（34 + 对手 10 个 CD 就绪位）替代 obs")
    # ★★ 2026-12-13（用户 m00365）：「观测维度中没有攻击判定框范围吗？这个也要
    #   加进观测维度里」。obs52 = obs42 ++ 攻击判定框 10 维（runtime/obs_hit.py）：
    #     42..44  hit_self_atk / hit_self_now / hit_s2o_gap
    #     45..47  hit_gap_x / hit_gap_y / hit_gap_z
    #     48..50  hit_opp_atk / hit_opp_now / hit_o2s_gap
    #     51      hit_s2o_vol
    #   它是 obs42 的超集（不是 obs44 的），所以与 --use-obs44/--use-obs50 互斥。
    ap.add_argument("--use-obs52", action="store_true",
                    help="用日志的 obs52（obs42 + 攻击判定框 10 维）替代 obs")
    # ★★ 2026-12-13（用户 m01702）：obs76 = obs52 ++ 忍者身份 24 维
    #   （runtime/obs_ninja.py）。用户原话：「对手的上场忍者的各项忍者信息
    #   （技能与普攻特点，秘卷功能）是否也在观测维度内？如果没有我建议加进去。」
    #     52..61  self：7 槽 CD 总帧（skill1/skill2/skill3/ult/scroll/summon/sub）
    #              + reach_med + reach_p90 + grab   ← 逐侧 10 维
    #     62..71  opp：同上（逐侧 10 维）
    #     72..75  gap_self_atk / gap_opp_atk / reach_diff / dash_any
    #   ⚠ 2026-12-13 04:5x 修：原注释写「52..58 self CD / 59..65 opp CD / 66..71
    #     reach+grab」，那是按特征分组的顺序，与实际向量（按侧分组）错位。
    #     reach/grab 来自 models/ninja_feat.json（scripts/build_ninja_feat.py 生成）。
    #   它是 obs52 的超集，与 --use-obs44/--use-obs50 互斥（自动置 obs52 级联）。
    ap.add_argument("--use-obs76", action="store_true",
                    help="用日志的 obs76（obs52 + 忍者身份/招式/秘卷 24 维）替代 obs")
    # ★★ 2026-12-13（用户 m01702 第三条加法）：obs82 = obs76 ++ 携带秘卷 6 维
    #   （runtime/obs_scroll.py）。秘卷槽 = SkillModel aid=40，id 在 +0x1c
    #   （实测随「更换→秘卷」变化：937030111 → 937020113），取前 5 位查
    #   models/scroll_official.json 得 cd / dmg_pct / 是否带硬控。
    #     76..78  self：scroll_cd / scroll_dmg / scroll_ctrl
    #     79..81  opp ：同上
    ap.add_argument("--use-obs82", action="store_true",
                    help="用日志的 obs82（obs76 + 携带秘卷 6 维）替代 obs")
    # ★★ 2026-11-12 深夜（第 9 轮，用户纠正驱动）：受击期无效意图改标签。
    #   用户原话：「挨打之后，角色处于受击状态，不能进行任何操作（除了替身)，
    #   只有替身脱离受击状态后才能移动。」+「受击不一定会浮空。」
    #
    #   实测（`.tmp/h9d_hitstun.py` / `h9k_why_age.py`，duel1 专家 3780 拍）：
    #     move 标签订单实际生效率：（按 why=自由决策 分组）
    #       age 0-2   32.3%     age 6-10  13.1%   ← 谷底，不是挨打当拍
    #       age 3-5   22.9%     age 11+   33.5%   ← 基线
    #     age 0 反而 66.9%（基线的 2.1 倍）—— 伤害结算在拍末，还没进受击。
    #   秒换算（10 Hz）：谷底 0.6~1.0 s = 连招结束后的倒地/起身阶段。
    #
    #   另一半「动不了」与受击无关：`why ∈ {atk_hold, hold_cast, hold_turn,
    #   hold_gate_block}` 组整体只有 14.7% 且**不随 age 变** → 那是技能前后摇，
    #   折 `仍然有效` 的标签，不能一起改。
    #
    #   所以只在「自由决策」且 age ∈ [3,10] 时改标 `still`（**不删样本**：
    #   那一拍角色确实站着不能动，still 才是真实发生的状态）。
    ap.add_argument("--hitstun-fix", action="store_true",
                    help="受击期（age 3..10 且 why 为空）的 move/atk 标签改标 still")
    ap.add_argument("--hitstun-lo", type=int, default=3,
                    help="--hitstun-fix 的 age 下限（默认 3，含）")
    ap.add_argument("--hitstun-hi", type=int, default=10,
                    help="--hitstun-fix 的 age 上限（默认 10，含）")
    # ★★ 2026-11-15（第四十九章）：幽灵 move 改标 still。
    #   跨 6 个批次实测「move 拍下一拍的实际位移」：
    #     专家批 gate20 84% 静默 / gate21 85% 静默
    #     网络批 why2 87% / why1 90%
    #   两批一样 → 这是游戏规则（出招后摇期间方向键不执行），不是网络缺陷。
    #   `.tmp/h49_animlock.py` 分档：age 0~2 静 81%、3~5 89%、6~10 98%、
    #   11~20 100%、21+ 只有 33% —— 唯一会动的是「完全自由」。
    #   日志的 `loc` 是决策前快照，动作效果体现在下一拍的 `loc` 上，
    #   所以判据用「相邻两拍的水平位移」，与 `.tmp/h49_phantom.py` 逐位一致。
    ap.add_argument("--move-fix", action="store_true",
                    help="★ 实测位移 <= --move-fix-eps 的 move(0..7) 改标 still(8)"
                         "（幽灵 move：出招后摇期方向键不执行）")
    ap.add_argument("--move-fix-eps", type=float, default=0.05,
                    help="--move-fix 的位移阈值（默认 0.05 身位）")
    # ★★ 2026-11-13（第 19 轮）：数据卫生闸门。
    #   `--bc-takeover` 的日志里 `action` 是网络自己的决策，混进 BC 训练集
    #   等于「让网络模仿自己」。本轮审计（`.tmp/h19c_takeover_audit.py`）：
    #   111 批里 23 个接管批次、20694 行、占 22% —— v13/v16/v17 全被污染。
    #   默认排除；要做自模仿/DAgger 式实验才加这个开关。
    # 默认排除接管批次：先按 bc_src 内容判据，老日志退回 TAKEOVER_TAGS 名单
    ap.add_argument("--allow-takeover", action="store_true",
                    help="★ 允许把 --bc-takeover 跑出来的批次当专家数据用"
                         "（默认排除：那些 action 是网络自己的决策，不是专家标签）")
    # ★ 2026-11-13（第十九章）：self_state(idx38) 换成 v2 四档。
    #   动机：idx38 实测**恒为 2**（17.16：take6 1002 拍里 2074/2078 是 2），
    #   等于死维；而用户 m13392 指出「挨打之后角色处于受击状态，不能进行任何
    #   操作（除了替身）」。`age`（距上次我方掉血几拍）才是「我现在能不能动」
    #   的直接代理，且运行时可由 hp_s(obs[0]) 逐拍自算 —— 不需读内存、不需重采。
    #   四档：0 自由 / 1 受击中(age 0..2) / 2 倒地·起身(age 3..10，h9k 谷底) /
    #        3 出招后摇(BUSY_WHY)。与 `runtime/obs_ext.self_state_level_v2()`
    #   以及 `runtime/autoplay.py` 的 `_SELF_BUSY` 三处必须同口径。
    ap.add_argument("--self-state-v2", action="store_true",
                    help="self_state(idx38) 换成 age 驱动的四档（0 自由/1 受击/2 倒地/3 后摇）")
    # ★ 2026-11-13（第二十一章）：v2 的第三档（后摇）是**动作回读**，会泄漏标签。
    #   证据（`.tmp/_gap2.py`，realcd3 6410 行）：
    #     P(后摇_t | 本拍出招)=65.7%   P(后摇_t | 上一拍出招)=100.0%
    #     P(后摇_t | 下一拍出招)=78.5%  通道基率 40.4%
    #   上一拍 100% 是合法的后摇惯性（技能没收完），但 `hold_cast` 这个 why
    #   **就是「本拍出了招」**，于是 v38 在结构上等于标签的一部分。
    #   反事实（`.tmp/h10_cf.py`）：把 v38 置 0，v18nf 在 realcd2 上
    #   top1 0.2264→0.3975、预测真奥义 33.6%→0.0%（真实 0.8%）。
    #   本开关把「后摇」并回「自由」，让该维只剩动作**之前**可观测的三态。
    ap.add_argument("--ss2-no-busy", action="store_true",
                    help="self_state v2 的后摇档并回 0（去标签泄漏；需同时开 --self-state-v2）")
    # ★ 2026-11-06 新增：帧堆叠。
    #   动机：读内存拿不到的维度分两类，而其中一大类（速度、是否在硬直、
    #   刚放过什么招、对手逼近速度）**根本不需要读内存** —— 它们全部是
    #   单帧观测对时间的导数，用最近 K 帧拼起来网络自己就能算出来。
    #   这是「补维度」里成本最低的一条：不改采集器、不改内存定位，只改建集。
    #   注意：堆叠必须在 **ep 边界**清零，否则一局的第一帧会拼上一局的最后一帧。
    ap.add_argument("--stack", type=int, default=1,
                    help="帧堆叠 K（默认 1 不堆叠）。输出维度 = DIM*K")
    # ★ 2026-11-10 新增：历史特征。
    #   动机（`.tmp/hist_entropy.py` 在 157 个采集文件 / 27145 个攻击样本上实测）：
    #     H(A) = 3.306 bits → H(A | 上一次按键动作) = 2.818 bits（降 0.488 bits，-14.8%）
    #     gap（距上次按键的帧数）分位 p10/p50/p90 = 6/9/33
    #   而 `.tmp/fold_diag.py` 显示：把「普攻 9 + 连段 17..21 + 长按 25/26」折叠成
    #   一类后，val_balacc 0.5231±0.0301 → 0.6066±0.0690、top1 0.70→0.82
    #   （5 seed 里 4 个明显涨）。→ 卡住 27 类的不是模型容量，是**这些类只由
    #   「上一拍按了什么 / 连段走到第几段」决定，而 obs42 里没有任何历史**。
    #   这一维不改采集器、不改内存定位，只改建集，是当前性价比最高的改动。
    #   编码：prev_act one-hot(27) + gap/64 截断一维 = 28 维 → 42+28 = 70。
    ap.add_argument("--hist", action="store_true",
                    help="追加历史特征（上一次按键动作 one-hot 27 维 + 距上次按键帧数 1 维）")
    # ★ 2026-11-11 新增：粗编码历史（--hist-coarse）。取代 --hist 的 28 维 one-hot。
    #   动机（`.tmp/cv_pool2.py` 证伪「加深历史」+ `.tmp/cv_pool3.py` 粗编码）：
    #     h1  prev1 one-hot(27)+gap     v9 池化 balacc 0.5323（Δ+0.0156）
    #     h2  再加 prev2 one-hot(27)    0.4953（Δ-0.0215，**变差**）
    #     h3  再加 prev3 one-hot(27)    0.5109（不显著）
    #     coarse   same+prev_family+gap 0.5419（Δ+0.0252，seed2 掉到 0.5222）
    #     coarse2  + prev2_family       0.5561（Δ+0.0393）
    #   机制：27,345 个攻击样本 / prev1..3 展开是 980 种上下文，每格 27 个
    #   → 熵虽然降了 1.5 bits，但每格样本不够，macro-recall 反而掉。
    #   把 prev 压成「族」（普攻族/奥义族/各技能各自一族，共 8 族 + 1 哑位）
    #   后，上下文数从 980 掉到 ~72，同样的样本量下每格样本数 ×13。
    #   三个折种子实测 Δ = +0.0393 / +0.0379 量级、σ 0.002，是 2σ 判据下的真信号。
    #   编码（12 维）：same_as_prev 1 + gap/64 1 + prev_family one-hot 9
    #                  + prev2_family one-hot 9 → 实际 2+9+9 = 20 维
    ap.add_argument("--hist-coarse", action="store_true",
                    help="追加**粗编码**历史特征（same_as_prev + 距上次按键帧数 + 上两次动作的族 one-hot）")
    # ★★★ 2026-11-13（第二十二章，H12）：追加「上一拍摇杆状态」9 维。
    #
    # 动机来自一个被修掉的 bug：`--hist` 的 prev_act 按设计只记 9..26（出招键），
    # 因为 `runtime/bc_actor.py:49` 写的就是 `MOVE = set(range(0,9))`、
    # `advance()` 里 `if a not in MOVE: self.prev_act = a`。
    # 于是 **obs 里完全没有「我上一拍往哪走」**，move_0..7 只能靠几何特征猜。
    #
    # 实测（`.tmp/h12_movehist2.py`，v18nf 110 文件 194923 行，行序重建 prev_move）：
    #   方向→方向（持续走）  n=82368   prev_move 一致 0.704 | 几何 0.179 | |偏差|<=1 占 0.897
    #   still→方向（起步）   n=16385   prev_move 0.000 | **几何 0.320** ← 几何唯一有用的场景
    #   方向→still（松手）   n=16634   prev_move 0.000 | 几何 0.000
    #   still→still（站着）  n=69308   prev_move 1.000 | 几何 0.000
    #   prev_move top2（本身份+相邻）命中 0.897，几何 top2 只有 0.296
    #
    # 而 per-class 诊断显示 OOD 塌得最狠的正是 move 族
    # （ID−OOD：4:+0.663 / 2:+0.589 / 6:+0.505 / 5:+0.467 / 1:+0.455 / 0:+0.410），
    # still 只差 +0.056。所以这 9 维应该直接补在 OOD 最大的短板上。
    #
    # 编码（9 维）：上一拍 action ∈ 0..8 的 one-hot；无上一拍（局首/首帧）全 0。
    # 注意：这里的「上一拍」取**日志行序里紧邻的上一行**，且只在 a ∈ 0..8 时更新；
    # 出招帧（9..26）不改它 —— 出招时摇杆通常还按着，保留上一个方向更接近真值。
    ap.add_argument("--hist-move", action="store_true",
                    help="追加「上一拍摇杆状态」one-hot 9 维（0..7 方向 + 8 静止）")

    a = ap.parse_args()
    # ★ 2026-11-12（第 8 轮）：obs50 是 obs42 的超集，同样要级联置位。
    #   漏了这一条会让 `_obs_of` 走 `r.get("obs")`（24 维）而 DIM 仍是 42，
    #   于是 `len(o) == DIM` 恒假 → "没有可用样本"（本轮踩过一次）。
    # ★ 2026-12-13：obs52 = obs42 ++ 判定框 10 维（超集）。先处理它，
    #   免得下面的 obs42 级联把「用户显式选了 52」误判成「与 42 冲突」。
    _obs82 = bool(getattr(a, "use_obs82", False))
    if _obs82:
        if getattr(a, "use_obs44", False) or getattr(a, "use_obs50", False):
            print("[bc_atk] --use-obs82 与 --use-obs44/--use-obs50 互斥，只能选一个")
            return 2
        a.use_obs76 = True          # obs82 以 obs76 为前半段（会再级联到 obs52/obs42）
    _obs76 = bool(getattr(a, "use_obs76", False))
    if _obs76:
        if getattr(a, "use_obs44", False) or getattr(a, "use_obs50", False):
            print("[bc_atk] --use-obs76 与 --use-obs44/--use-obs50 互斥，只能选一个")
            return 2
        a.use_obs52 = True          # obs76 以 obs52 为前半段（会再级联到 obs42）
        a.use_obs42 = True
    _obs52 = bool(getattr(a, "use_obs52", False))
    if _obs52:
        if getattr(a, "use_obs44", False) or getattr(a, "use_obs50", False):
            print("[bc_atk] --use-obs52 与 --use-obs44/--use-obs50 互斥，只能选一个")
            return 2
        a.use_obs42 = True          # obs52 直接以 obs42 为前半段
    if getattr(a, "use_obs44", False):
        # obs44 是 obs34 的超集（24+10+10），不是 obs42 的超集 —— 独立第四档。
        # 与 obs42/obs50 同时置位是**语义冲突**（一列塞两种向量），直接拒。
        if a.use_obs42 or getattr(a, "use_obs50", False):
            print("[bc_atk] --use-obs44 与 --use-obs42/--use-obs50 互斥，只能选一个")
            return 2
        a.use_obs34 = True
    if getattr(a, "use_obs50", False):
        a.use_obs42 = True
    if a.use_obs42:
        a.use_obs40 = True
    if a.use_obs40:
        a.use_obs35 = True
    if getattr(a, "use_obs_sub", False):
        a.use_obs35 = True          # obs43 以 obs35 为前半段
    if a.use_obs35:
        a.use_obs34 = True          # obs35/40/42 都是 obs34 的超集
    if a.stack < 1:
        print("[bc_atk] --stack 必须 >= 1")
        return 2

    if getattr(a, "files", ""):
        _lst = []
        with io.open(a.files, "r", encoding="utf-8") as _fh:
            for _ln in _fh:
                _s = _ln.strip()
                if not _s or _s.startswith("#"):
                    continue
                _lst.append(_s)
        files = [os.path.join(CAP, _s) for _s in _lst]
        _miss = [f for f in files if not os.path.exists(f)]
        if _miss:
            print("[bc_atk] --files 里有 %d 个文件不存在，例如 %s"
                  % (len(_miss), os.path.basename(_miss[0])))
            return 3
        print("[bc_atk] --files %s：显式清单 %d 个文件（不随 glob 漂移）"
              % (os.path.basename(a.files), len(files)))
    else:
        files = sorted(glob.glob(os.path.join(CAP, a.glob)))
    if a.only:
        _on = [x.strip() for x in a.only.split(",") if x.strip()]
        _before = len(files)
        files = [f for f in files
                 if any(x in os.path.basename(f) for x in _on)]
        files = [f for f in files if not f.endswith("-reattr.jsonl")]
        print("[bc_atk] --only %s：%d → %d 个文件"
              % (",".join(_on), _before, len(files)))
    if a.exclude:
        _ex = [x.strip() for x in a.exclude.split(",") if x.strip()]
        _before = len(files)
        files = [f for f in files if not any(x in os.path.basename(f) for x in _ex)]
        print("[bc_atk] --exclude %s：%d → %d 个文件"
              % (",".join(_ex), _before, len(files)))
    # ★★ 2026-11-13（第 19 轮，最严重的一条数据卫生问题）：
    #   `--bc-takeover` 跑出来的日志里 `action` 是**网络自己的决策**，
    #   拿去训 BC 就是「让网络模仿自己」，闭环自我强化。
    #   本轮实测（.tmp/h19c_takeover_audit.py）：111 批里 23 个是接管批次、
    #   20694 行，占 22%；而 v13/v16/v17 三个数据集全都混进去了。
    #   反向也验证过（.tmp/h19d_contam_entropy.py）：接管批次动作熵 2.57 vs
    #   专家 1.97 —— 污染不是「抬高指标」，而是**稀释**（纯专家 v13 池化
    #   0.7126 > 受污染 0.66~0.70）。所以它既没有让指标虚高，也一直在
    #   悄悄拉低指标、并让「专家 vs 网络」的所有对比失去意义。
    #
    #   默认排除，只留 `--allow-takeover` 显式打开的通道（做自模仿实验时才需要）。
    #   ★ 名单已提到模块级 `TAKEOVER_TAGS`（见文件上方），这里不再重复定义。
    if not getattr(a, "allow_takeover", False):
        _before = len(files)
        # ★★ 2026-11-14（第三十二章 e）：内容判据优先，tag 名单只给老日志兜底。
        #   三分类：True=接管 / False=专家 / None=列不存在（老日志）。
        _verdict = {f: file_is_takeover(f) for f in files}
        _by_src = [f for f in files if _verdict[f] is True]
        _by_tag = [f for f in files
                   if _verdict[f] is None
                   and any(t in os.path.basename(f) for t in TAKEOVER_TAGS)]
        # 名单说接管、内容说是专家 —— 这才是 fold1 那类假阳性，要显式报出来
        _tag_but_exp = [f for f in files
                        if _verdict[f] is False
                        and any(t in os.path.basename(f) for t in TAKEOVER_TAGS)]
        _drop = _by_src + _by_tag
        _dropset = set(_drop)
        files = [f for f in files if f not in _dropset]
        if _drop:
            print("[bc_atk] ★ 自动排除接管批次 %d 个（--bc-takeover 的产物，"
                  "action 是网络决策，不能当专家标签）；其中 内容判据 %d / 名单兜底 %d"
                  % (len(_drop), len(_by_src), len(_by_tag)))
            for f in sorted(_drop):
                why = "bc_src" if f in _by_src else "tag"
                print("[bc_atk]    [%s] %s" % (why, os.path.basename(f)))
            print("[bc_atk]   文件 %d → %d（如确需自模仿实验，加 --allow-takeover）"
                  % (_before, len(files)))
        if _tag_but_exp:
            # ★ 这条是「名单不准」的直接证据：内容里 `bc_src` 全是 exp/None，
            #   即 BCActor 根本没加载，动作全是专家的。历史上 `fold1` 就是
            #   这样被误杀在训练集外的（`.tmp/h32d_fold1.py` 实测出招率 13.8%，
            #   与 h4c/duel1 的 15% 一档，是货真价实的专家数据）。
            print("[bc_atk] ★ 名单里有 %d 个批次其实是专家数据（bc_src 非 bc），"
                  "已保留：" % len(_tag_but_exp))
            for f in sorted(_tag_but_exp):
                print("[bc_atk]    [keep] %s" % os.path.basename(f))
    if not files:
        print("[bc_atk] 没有匹配文件: %s" % a.glob)
        return 1
    print("[bc_atk] 文件 %d 个" % len(files))

    S, A, R, S2, D, U = [], [], [], [], [], []
    HS = []         # --hist 的历史特征（27 维 prev_act one-hot + 1 维 gap/64）
    HM = []         # --hist-move 的「上一拍摇杆状态」one-hot 9 维
    _hmv_last = -1  # 上一拍 a∈0..8 的值；出招帧不更新它
    HC = []         # --hist-coarse 的粗编码历史（HC_DIM 维）
    G = []          # 分组键「文件名#局号」：训练/评估必须按它切，不能按帧切
    _hc_prev = []   # 粗编码：最近按过的动作（新的在前，最多留 2 个）
    skip_move = skip_nostate = skip_badlive = 0
    # DIM/KEY：obs24 默认；--use-obs34 → 34；--use-obs35 → 35（obs35 是超集）
    # ★ 2026-11-12（第 8 轮）：--use-obs50 走 obs42 取原向量 + 现算 8 个派生态。
    DERIV = 8 if getattr(a, "use_obs50", False) else 0
    if _obs82:
        DIM, KEY = 82, "obs82"
    elif _obs76:
        DIM, KEY = 76, "obs76"
    elif _obs52:
        DIM, KEY = 52, "obs52"
    elif getattr(a, "use_obs44", False):
        DIM, KEY = 44, "obs44"
    elif a.use_obs42 or getattr(a, "use_obs50", False):
        DIM, KEY = 42, "obs42"
    elif a.use_obs40:
        DIM, KEY = 40, "obs40"
    elif a.use_obs35:
        DIM, KEY = 35, "obs35"
    elif a.use_obs34:
        DIM, KEY = 34, "obs34"
    else:
        DIM, KEY = STATE_DIM, "obs"
    # ★ 2026-12-13 23:4x：--use-obs-sub 不动 DIM/KEY（前半段仍是 obs35），
    #   只在尾部追加 8 维子技能/派生技。这样 obs43 = obs35 本来就能读到，
    #   老语料（没有 cds 字段的 teach-*.jsonl）也照样能建集 —— 那 8 维写 0。
    SUB_ADD = OS.SUB_DIM if getattr(a, "use_obs_sub", False) else 0
    DIM_OUT = DIM + DERIV + SUB_ADD   # 写进 npz 的实际维度（obs50=50 / obs43=43）
    skip_no34 = 0

    # ── 派生 8 维（obs50）──────────────────────────────────────────────
    # 全部从日志已有字段现算，不依赖采集器改动：
    #   `loc.dist`（口径与 obs[19] 一致：obs[19] = dist / 15.75，实测 mean_err 4e-4）
    #   `hp_s` / `hp_o`
    # REACH 与 `runtime/autoplay.py` 的 REACH_CAP（H4a 落地版）逐位一致 ——
    # 不一致会让「射程就绪位」和决策层的判断打架，比不加还糟。
    REACH50 = (("attack", 3.00), ("skill1", 4.00), ("skill3", 2.20),
               ("c1c2", 1.50), ("c3a", 3.00), ("c1a", 2.70))
    RECENT_TICKS = 8        # 0.8 s @10 Hz，与 obs_ext 的 LAND_MEM_TICKS 同量级

    def _derive50(rows):
        """为整局算出 8 个派生维，返回 list（长度 = len(rows)，每项是 8 个 float）。

        必须**按整局**算（要回看最近 8 拍），所以不能塞进逐行循环里。
        ep 变化时状态清零 —— 与 build 的主循环同一口径。
        """
        out = [None] * len(rows)
        hp_s_prev = None
        hp_o_prev = None
        at_age = 99          # 距上一次「我掉血」过了几拍
        oh_age = 99          # 距上一次「对手掉血」过了几拍
        cur_ep = object()
        for i, r in enumerate(rows):
            ep = r.get("ep")
            if ep != cur_ep:
                cur_ep = ep
                hp_s_prev = hp_o_prev = None
                at_age = oh_age = 99
            hs = r.get("hp_s")
            ho = r.get("hp_o")
            try:
                hs = float(hs) if hs is not None else None
            except Exception:
                hs = None
            try:
                ho = float(ho) if ho is not None else None
            except Exception:
                ho = None
            if hs is not None and hp_s_prev is not None and hs < hp_s_prev - 1e-6:
                at_age = 0
            else:
                at_age += 1
            if ho is not None and hp_o_prev is not None and ho < hp_o_prev - 1e-6:
                oh_age = 0
            else:
                oh_age += 1
            hp_s_prev, hp_o_prev = hs, ho
            d = (r.get("loc") or {}).get("dist")
            try:
                d = float(d)
            except Exception:
                d = None
            v = [1.0 if at_age <= RECENT_TICKS else 0.0]
            for _nm, _rr in REACH50:
                v.append(1.0 if (d is not None and d <= _rr) else 0.0)
            v.append(1.0 if oh_age <= RECENT_TICKS else 0.0)
            out[i] = v
        return out

    def _obs_of(r):
        """取状态向量：按 --use-obs3x 取对应键，没有就跳过（不拿低维凑数）。"""
        if not a.use_obs34:
            return r.get("obs")
        v = r.get(KEY)
        if v and len(v) == DIM:
            return v
        return None

    # ── 受击 age（--hitstun-fix 用）──────────────────────────────────
    # age = 距上一次「hp_s 下降」过了几拍。0 表示这一拍掉了血。
    # 与 `_derive50` 里的 at_age 同源同口径，两处必须一致，否则
    # 「派生维说受击、标签却没改」会让网络看到自相矛盾的样本。
    def _hitstun_age(rows):
        n = len(rows)
        out = [9999] * n
        hp_prev = None
        age = 9999
        cur_ep = object()
        for i, r in enumerate(rows):
            ep = r.get("ep")
            if ep != cur_ep:
                cur_ep = ep
                hp_prev = None
                age = 9999
            hs = r.get("hp_s")
            try:
                hs = float(hs) if hs is not None else None
            except Exception:
                hs = None
            if hs is not None and hp_prev is not None and hs < hp_prev - 1e-6:
                age = 0
            else:
                age = age + 1 if age < 9999 else 9999
            hp_prev = hs
            out[i] = age
        return out

    # ★ 2026-11-13（第十九章）：`self_state` v2 的后摇白名单。
    #   必须与 `runtime/autoplay.py` 里 `_SELF_BUSY` 的判据一一对应
    #   （那里是 `atk_hold>0 or combo_lock>0 or sub_hold>0`）。
    #   对应关系：atk_hold/hold_cast/hold_turn/hold_gate_block → atk_hold>0；
    #            combo_lock → combo_lock>0；sub_hold → sub_hold>0。
    #   `stick_reset`/`in_pos_wait` 不属于「发不出走位」，所以**不在**白名单里。
    BUSY_WHY = ("atk_hold", "hold_cast", "hold_turn", "hold_gate_block",
                "combo_lock", "sub_hold")

    # 「自由决策」的 why 白名单：只有这些说明这一拍**没有**被技能前后摇占用。
    # 那是后摇，改标签会把有效的「我在出招」信息抹成 still。
    _HS_FREE_WHY = ("", None)
    hs_lo = int(getattr(a, "hitstun_lo", 3))
    hs_hi = int(getattr(a, "hitstun_hi", 10))
    mv_eps = float(getattr(a, "move_fix_eps", 0.05))
    hs_fixed = [0]
    mv_fixed = [0]        # --move-fix 改标计数

    K = int(a.stack)
    OUT_DIM = DIM_OUT * K

    # ★ 2026-11-13（第十九章）：self_state v2 的列向量（每文件重算）。
    #   档位定义在 `runtime/obs_ext.self_state_level_v2()`，这里用同一套边界，
    #   避免「运行时一档、建集一档」的静默错位。
    I_SS2 = 34 + 4          # obs40/42 里 self_state 的下标（=38）
    SS2_HURT_HI = 2         # age 0..2 → 1（受击中）
    SS2_DOWN_HI = 10        # age 3..10 → 2（倒地/起身）

    def _self_state_v2_col(rows):
        """按文件算 self_state v2 四档（0 自由 / 1 受击 / 2 倒地起身 / 3 后摇）。

        `--ss2-no-busy` 时把 3（后摇）并回 0：后摇档由本拍 `why` 决定，
        而 `hold_cast`/`hold_turn` 这类 why 本身就是「本拍出了招」，
        等于把标签的一部分写进输入（第二十一章）。并回后只剩
        「受击中 / 倒地起身 / 自由」三态，都是动作之前可观测的。
        """
        age = _hitstun_age(rows)
        drop_busy = bool(getattr(a, "ss2_no_busy", False))
        out = []
        for i, r in enumerate(rows):
            busy = r.get("why") in BUSY_WHY
            if busy:
                out.append(0.0 if drop_busy else 3.0)
                continue
            a0 = age[i]
            if a0 <= SS2_HURT_HI:
                out.append(1.0)
            elif a0 <= SS2_DOWN_HI:
                out.append(2.0)
            else:
                out.append(0.0)
        return out

    def _stack_series(rows):
        """把一局的 obs 序列变成帧堆叠序列。

        返回 list，长度与 rows 一致；只有 obs 合法的位置才有 ndarray(OUT_DIM)，
        其余是 None。K=1 时逐元素等于原 obs（不改任何既有行为）。

        ★ 为什么必须按 ep 清零：不清零的话，每局第一帧会拼上**上一局最后几帧**，
          那几帧属于另一个对手/另一套血量，等于往数据里塞噪声。
        ★ 为什么用「所有行」而不是「只有攻击行」喂窗口：历史里本来就大部分是走位，
          丢掉走位帧等于让网络看不到「我是怎么走到这个位置的」。
        """
        out = [None] * len(rows)
        win = []
        cur_ep = object()
        for i, r in enumerate(rows):
            ep = r.get("ep")
            if ep != cur_ep:
                cur_ep = ep
                win = []
            o = _obs_of(r)
            v = None
            if o and len(o) == DIM:
                cand = np.asarray(o, dtype=np.float32)
                # ★ obs50：原 42 维 + 8 个派生态（追加在尾部）
                if DERIV and Dv is not None and Dv[i] is not None:
                    cand = np.concatenate(
                        [cand, np.asarray(Dv[i], dtype=np.float32)])
                # ★ obs43：再追加子技能/派生技 8 维（缺 CD 快照写 0）
                if SUB_ADD and Sv is not None:
                    cand = np.concatenate(
                        [cand, np.asarray(Sv[i], dtype=np.float32)])
                if np.all(np.isfinite(cand)):
                    v = cand
                    win.append(cand)
                    if len(win) > K:
                        del win[0]
            else:
                # 这一行没有合法 obs：窗口不推进，但也不该让它把历史清掉
                pass
            if not win:
                continue
            pad = [win[0]] * (K - len(win))
            out[i] = np.concatenate(pad + list(win)).astype(np.float32)
        return out

    def _apply_ss2(vec, i, rows_len=None):
        """把 vec 的 idx38（self_state）换成 v2 四档；`--self-state-v2` 关时原样返回。

        `vec` 可能是 (42,) 或 (42+8,)（obs50），idx38 都是原 42 维里的那一位。
        四个档位定义在 `runtime/obs_ext.self_state_level_v2()`，与运行时同源。
        """
        if not getattr(a, "self_state_v2", False) or AG2 is None or vec is None:
            return vec
        n = rows_len if rows_len is not None else len(AG2)
        if i < 0 or i >= n or i >= len(AG2):
            return vec
        out = np.array(vec, dtype=np.float32, copy=True)
        out[I_SS2] = AG2[i]
        return out

    _hk_ep = object()      # 历史特征：上一拍的 ep（变化即清零）
    _hk_act = -1           # 历史特征：上一次**按键**动作（走位不算）
    _hk_i = None           # 历史特征：上一次按键所在的行号（算 gap）
    _hk_src_log = [0]      # 统计：历史特征取自日志 hk 字段的样本数
    _hk_src_reb = [0]      # 统计：历史特征靠行序重建的样本数
    ss2_changed = [0]      # 统计：self_state 被改写过的样本数
    for f in files:
        rows = []
        for line in open(f, encoding="utf-8"):
            try:
                rows.append(json.loads(line))
            except Exception:
                pass
        Sv = OS.col_of_rows(rows) if SUB_ADD else None
        St = _stack_series(rows) if K > 1 else None
        Dv = _derive50(rows) if DERIV else None
        AG = _hitstun_age(rows) if a.hitstun_fix else None
        # ★ 2026-11-13（第十九章）：self_state v2 需要在**每个文件**重算（按 ep 分段），
        #   而且与 --hitstun-fix 用同一个 age 口径 —— 两处如果各算一套，
        #   「改标说受击、self_state 说自由」的样本会互相打脸。
        AG2 = _self_state_v2_col(rows) if a.self_state_v2 else None
        # ★ 2026-11-15（第四十九章）：每拍的「下一拍水平位移」。
        #   `loc` 是决策前快照，所以 t 拍的动作效果在 t+1 拍的 `loc` 上。
        #   末拍 / 缺 loc / 跨局 → None（不改标，保持原样）。
        MV = None
        if a.move_fix:
            MV = [None] * len(rows)
            _mv_ep = object()
            for _i, _r in enumerate(rows):
                _e = _r.get("ep")
                if _e != _mv_ep:
                    _mv_ep = _e
                    # 跨局：这一拍不动（下一拍属于新局，位移无意义）
                    continue
                if _i + 1 >= len(rows):
                    continue
                _p0 = (_r.get("loc") or {}).get("self")
                _p1 = (rows[_i + 1].get("loc") or {}).get("self")
                if not _p0 or not _p1:
                    continue
                try:
                    _dx = float(_p1[0]) - float(_p0[0])
                    _dz = float(_p1[2]) - float(_p0[2])
                except (TypeError, ValueError, IndexError):
                    continue
                MV[_i] = (_dx * _dx + _dz * _dz) ** 0.5
        _fbase = os.path.basename(f)
        # ★ 2026-11-11：跨文件必须重置行号基准。`i` 是**文件内**下标，
        #   而 `_hk_i` 会带着上一个文件的值过来 → `i - _hk_i` 变成大负数，
        #   再被 `min(1.0, x)` 原样保留（min 只封上界），于是 gap 出现
        #   -10.94 / -10.05 这类值。这就是 `--hist-coarse` 落地版比
        #   cv_pool3 少一半增益（+0.0211 vs +0.0393）的直接原因。
        #   ★★★ 2026-11-13 追加：同一处还必须清 `_hmv_last` / `_hc_prev`，
        #   并把 `_hk_ep` 退回哨兵值。原因（`runtime/bc_actor.py` 自检实测抓到的）：
        #   每局清零靠 `if _ep_now != _hk_ep`，而 ep 在**每个文件里都从 0 重新数**
        #   —— 上一个文件最后一拍 ep=0、下一个文件第一拍 ep=0，**ep 没变即不触发
        #   清零**，上一个文件最后一拍的 move 就被当成「新组第 0 帧的上一拍」。
        #   实测：`bc_atk_v18nf_hm79.npz` 有 57 行（0.03%）prev_move 对不上，
        #   全部落在组内 pos=0（53 行）/ pos=1（4 行），其中 47 行是
        #   「重建为全零、参考值带着上个文件最后一个 move」。
        #   group 是 `文件名#局号`，跨文件就是跨组，所以这是真泄漏
        #   （弱，但方向明确：让「上一拍在走」在局首凭空成立）。
        _hk_act, _hk_i = -1, None
        _hk_ep = object()
        _hmv_last = -1
        _hc_prev.clear()
        for i, r in enumerate(rows):
            act = r.get("action")
            if act is None:
                continue
            # ★ 2026-12-13：假活帧（退局/掉线后的残影）默认丢弃，见 --keep-bad-live。
            if not a.keep_bad_live and r.get("live_ok") is False:
                skip_badlive += 1
                continue
            # ★★ 2026-11-12 深夜（第 9 轮）：受击期无效意图改标 still。
            #   必须放在 MOVE 过滤**之前** —— 否则改标后的 8 会被
            #   `--keep-still` 的判据吃掉（顺序错了会静默少样本）。
            #   三个条件同时满足才改：
            #     ① age ∈ [hs_lo, hs_hi]（默认 3..10，h9k 实测的谷底区间）；
            #     ② `why` 为空（自由决策，没被技能前后摇占用）；
            #     ③ 原来是 move(0..7) 或 atk(9..26)，still(8) 本来就不动。
            #   **改标而不是删除**：那一拍角色确实站着不能动，still 才是真实状态；
            #   删掉会让「受击后」这个上下文从数据集里消失，网络反而更学不到。
            if a.hitstun_fix and AG is not None:
                _ag = AG[i]
                if hs_lo <= _ag <= hs_hi and r.get("why") in _HS_FREE_WHY \
                        and int(act) != 8:
                    r = dict(r)          # 不污染调用方持有的行对象
                    r["action"] = 8
                    if isinstance(r.get("aname"), str):
                        r["aname"] = "still"
                    act = 8
                    hs_fixed[0] += 1
            # ★★ 2026-11-15（第四十九章）：幽灵 move 改标 still。
            #   必须在 MOVE 过滤之前（顺序错了改标后的 8 会被 keep_still 判据吃掉）。
            #   条件：① 原来是 move(0..7)；② 实测下一拍位移 <= eps（真没动）。
            #   **改标不删样本**：那一拍角色确实站着，still 才是真实状态；
            #   删掉会让「想走但走不动」这个上下文从数据集里消失。
            if a.move_fix and MV is not None and 0 <= i < len(MV):
                _d = MV[i]
                if _d is not None and _d <= mv_eps and int(act) in MOVE:
                    r = dict(r)
                    r["action"] = 8
                    if isinstance(r.get("aname"), str):
                        r["aname"] = "still"
                    act = 8
                    mv_fixed[0] += 1
            if act in MOVE and not (a.keep_still and act == 8):
                # ★ 2026-11-12 深夜：`--keep-move` 时 0..7 也保留，只丢 still(8)
                #   —— 8 是「没按键的填充帧」，一局里占一半，全留会把
                #   类别分布压成一坨（still 会占 ~50%）。0..7 才是真决策。
                if not (a.keep_move and act != 8):
                    skip_move += 1
                    continue
            # ★ 2026-11-10：历史特征。`_hk_act/_hk_i` 只在**非移动**动作上更新
            #   （与 `.tmp/hist_entropy.py` 的口径一致：走位/静止不算「按键」）。
            #   每局（ep 变化）清零，避免把上一局最后一拍带进新局第一帧。
            _ep_now = r.get("ep")
            if _ep_now != _hk_ep:
                _hk_ep = _ep_now
                _hk_act, _hk_i = -1, None
                _hmv_last = -1
                _hc_prev.clear()
            if a.hist:
                _h = np.zeros(28, dtype=np.float32)
                # ★ 2026-11-10：优先用日志里的 `hk`（采集时按真实决策时刻记的），
                #   没有该字段的老日志才回退到「从这里往前找上一个按键」的重建。
                #   两者口径相同（只数 9..26），但日志自带的值是**运行时真值**，
                #   不依赖行序假设，更可信。
                _hkr = r.get("hk")
                if isinstance(_hkr, (list, tuple)) and len(_hkr) == 2:
                    _pa, _gp = _hkr
                    if isinstance(_pa, int) and 0 <= _pa < 27:
                        _h[_pa] = 1.0
                    if isinstance(_gp, (int, float)) and _gp >= 0:
                        _h[27] = min(1.0, float(_gp) / 64.0)
                    _hk_src_log[0] += 1
                else:
                    if 0 <= _hk_act < 27:
                        _h[_hk_act] = 1.0
                    _h[27] = 0.0 if _hk_i is None else min(1.0, (i - _hk_i) / 64.0)
                    _hk_src_reb[0] += 1
            else:
                _h = None
            if a.hist_coarse:
                _c = np.zeros(HC_DIM, dtype=np.float32)
                _cur = int(act)
                # ★ 2026-11-11：粗编码一律走**行序重建**（_hc_prev + (i-_hk_i)），
                #   不再读日志 `hk` 字段。理由是实测出来的，不是猜的：
                #   （`.tmp/cv_hcdiag.py` / `.tmp/cv_gapdiag.py`，v9 数据集，fold 1/2 配对）
                #     same=row, gap=sample  Δ +0.0294   ← 本实现
                #     same=hk,  gap=frame   Δ +0.0207
                #     same=row, gap=frame   Δ +0.0130
                #     same=hk,  gap=sample   Δ +0.0039
                #   同源（same/gap 都来自行序）> 混用；且日志 `hk` 的 gap 里有 -10.94 /
                #   -10.05 这类**负值**（npz 里 95 个唯一值，行序只有 2 个），说明
                #   采集侧 `_hk_t` 与 `t` 的口径不一致，直接当帧间隔会引入噪声。
                #   增益本身来自 family one-hot，不是 gap（gap 置 0 也涨 +0.0141）。
                if _hc_prev:
                    _c[0] = 1.0 if _hc_prev[0] == _cur else 0.0
                    _c[2 + _fam(_hc_prev[0])] = 1.0
                if _hk_i is not None:
                    _c[1] = min(1.0, (i - _hk_i) / 64.0)
                if len(_hc_prev) >= 2:
                    _c[2 + NFAM + _fam(_hc_prev[1])] = 1.0
                elif len(_hc_prev) >= 1:
                    _c[2 + NFAM + _fam(_hc_prev[0])] = 1.0
            else:
                _c = None
            if K > 1:
                v = St[i]
                if v is None:
                    skip_nostate += 1
                    if a.use_obs34:
                        skip_no34 += 1
                    continue
                nx = St[i + 1] if i + 1 < len(rows) else None
                if nx is None:
                    nx = v
            else:
                obs = _obs_of(r)
                if not obs or len(obs) != DIM:
                    skip_nostate += 1
                    if a.use_obs34:
                        skip_no34 += 1
                    continue
                v = np.asarray(obs, dtype=np.float32)
                # ★ 2026-11-12（第 8 轮）：obs50 的 8 个派生态必须在这条 K==1
                #   分支里也拼上。第一版只改了 `_stack_series`（K>1 才走），
                #   于是 obs50 建出来的 npz 仍是 42 维 —— 实测 states (6864, 42)。
                if DERIV and Dv is not None and Dv[i] is not None:
                    v = np.concatenate([v, np.asarray(Dv[i], dtype=np.float32)])
                # ★ obs43：子技能 8 维（缺 CD 快照写 0，不丢样本）
                if SUB_ADD and Sv is not None:
                    v = np.concatenate([v, np.asarray(Sv[i], dtype=np.float32)])
                # ★ 2026-11-13（第十九章）：self_state(idx38) 换成 v2 四档。
                #   放在 obs50 拼接**之前**（idx38 是原 42 维里的位，派生维在后面），
                #   否则会写错位置。
                v = _apply_ss2(v, i)
                # 距离/坐标缺失的帧学不了（NaN 进网络会把整批梯度毁掉）
                if not np.all(np.isfinite(v)):
                    skip_nostate += 1
                    continue
                nx = _obs_of(rows[i + 1]) if i + 1 < len(rows) else None
                if nx and len(nx) == DIM:
                    nx = np.asarray(nx, dtype=np.float32)
                    if DERIV and Dv is not None and (i + 1) < len(Dv) \
                            and Dv[i + 1] is not None:
                        nx = np.concatenate(
                            [nx, np.asarray(Dv[i + 1], dtype=np.float32)])
                    if SUB_ADD and Sv is not None and (i + 1) < len(Sv):
                        nx = np.concatenate(
                            [nx, np.asarray(Sv[i + 1], dtype=np.float32)])
                    nx = _apply_ss2(nx, i + 1, rows_len=len(rows))
                else:
                    nx = None
                if nx is None or nx.shape[0] != DIM_OUT or not np.all(np.isfinite(nx)):
                    nx = v
            # ★ 2026-11-09：`dones` 必须真标局末。
            #   原来写死 0.0 → GAE 的 `nonterm = 1 - dones[t]` 恒 1 →
            #   跨局不断流，return 从第一局累加到最后（实测 +1236，
            #   value loss 16467，advantage 完全失真）。
            #   判据：下一条可用样本的 ep 不同，或本样本是文件最后一条。
            _ep_here = r.get("ep", 0)
            _is_last = True
            for _j in range(i + 1, len(rows)):
                if rows[_j].get("action") is None:
                    continue
                _is_last = (rows[_j].get("ep", 0) != _ep_here)
                break
            S.append(v)
            A.append(int(act))
            _r = float(r.get("reward") or 0.0)
            # ★ 2026-11-09：历史批次是用 R_WIN=±200 记的，而 nrt_env 已改成 ±20。
            #   不归一会让旧数据的终局信号比新数据强 10 倍，GAE 又被少数样本主导。
            #   判据取「|r| > TERM_R_CLIP」：实测普通步 99.9% 分位是 204，
            #   而 99% 分位只有 16.94 —— 20 这个门槛只命中终局那一拍。
            if _r > TERM_R_CLIP:
                _r = TERM_R_NEW
            elif _r < -TERM_R_CLIP:
                _r = -TERM_R_NEW
            R.append(_r)
            S2.append(nx)
            D.append(1.0 if _is_last else 0.0)
            U.append(1.0 if np.all(np.isfinite(v)) else 0.0)
            if a.hist:
                HS.append(_h)
            if a.hist_move:
                _m = np.zeros(9, dtype=np.float32)
                if 0 <= _hmv_last <= 8:
                    _m[_hmv_last] = 1.0
                HM.append(_m)
            if a.hist_coarse:
                HC.append(_c)
            G.append("%s#%s" % (_fbase, r.get("ep", 0)))
            # 历史状态更新放在 append 之后：当前这一拍的动作用于**下一拍**的特征
            # ★★★ 2026-11-13（第二十二章）修：原来这里是无条件
            #     `_hk_act, _hk_i = int(act), i`
            #   与上面 `:620` 的注释「只在**非移动**动作上更新（走位/静止不算按键）」
            #   直接矛盾，也与线上 `runtime/bc_actor.py:84` 的
            #   `if a not in MOVE: self.prev_act = a` 不一致。
            #
            #   后果（实测）：`data/bc_atk_v18nf_nl70.npz` 的 prev_act one-hot 里
            #   有 **70746 / 194923 帧（36.3%）落在 0..7** —— 那是 move 索引，
            #   而日志 `hk` 字段的 110 个文件里 **一个 0..7 都没有**（`hk[0]` 只有
            #   9..26 与 -1），证明这 70746 帧全部来自行序重建分支的这个 bug。
            #
            #   影响面：§22.5 关于「move 粘性」的整段分析建立在 prev_act 之上，
            #   而 prev_act 在全帧口径下有 36% 是 move 自己 —— **等于用 move 预测
            #   move**，测出来的 0.725 沿用率是自指涉的假信号，不是「上一拍出招」。
            #   本书第二十二章的结论已按此更正。
            if not a.hist or int(act) not in MOVE:
                _hk_act, _hk_i = int(act), i
            if 0 <= int(act) <= 8:
                _hmv_last = int(act)
            if a.hist_coarse:
                _hc_prev.insert(0, int(act))
                del _hc_prev[2:]

    if not S:
        print("[bc_atk] 没有可用样本")
        return 1
    S = np.stack(S)
    if a.hist:
        HS = np.stack(HS)
        print("[bc_atk] 历史特征 %d 维：prev_act one-hot 27 + gap/64 1；"
              "非零 prev_act 占比 %.1f%%，gap 中位 %.0f 帧"
              "（取自日志 hk 字段 %d 条 / 行序重建 %d 条）"
              % (HS.shape[1], 100.0 * float((HS[:, :27].sum(1) > 0).mean()),
                 float(np.median(HS[:, 27])) * 64, _hk_src_log[0], _hk_src_reb[0]))
        S = np.concatenate([S, HS], axis=1).astype(np.float32)
    if a.hist_coarse:
        HC = np.stack(HC)
        print("[bc_atk] 粗编码历史 %d 维：same_as_prev 1 + gap/64 1 + "
              "prev_family one-hot %d + prev2_family one-hot %d；"
              "same_as_prev 命中率 %.1f%%，gap 中位 %.0f 帧"
              % (HC.shape[1], NFAM, NFAM,
                 100.0 * float(HC[:, 0].mean()),
                 float(np.median(HC[:, 1])) * 64))
        S = np.concatenate([S, HC], axis=1).astype(np.float32)
    if a.hist_move:
        HM = np.stack(HM)
        print("[bc_atk] move 历史 %d 维：上一拍摇杆 one-hot(0..7 方向 + 8 静止)；"
              "有上一拍的占比 %.1f%%"
              % (HM.shape[1], 100.0 * float((HM.sum(1) > 0).mean())))
        S = np.concatenate([S, HM], axis=1).astype(np.float32)
    A = np.asarray(A, dtype=np.int64)
    R = np.asarray(R, dtype=np.float32)
    S2 = np.stack(S2)
    D = np.asarray(D, dtype=np.float32)
    U = np.asarray(U, dtype=np.float32)

    print("[bc_atk] 样本 %d（丢移动 %d / 丢缺状态 %d / 丢假活 %d）"
          % (len(A), skip_move, skip_nostate, skip_badlive))
    if a.hitstun_fix:
        print("[bc_atk] --hitstun-fix：受击期（age %d..%d，why 为空）改标 still %d 帧"
              % (hs_lo, hs_hi, hs_fixed[0]))
    if a.move_fix:
        print("[bc_atk] --move-fix：实测位移 <= %.3f 的 move 改标 still %d 帧"
              % (mv_eps, mv_fixed[0]))
        if mv_fixed[0] == 0:
            print("[bc_atk] ★ 警告：--move-fix 一帧都没改 —— 判据没生效"
                  "（检查日志有没有 loc.self / 是否只有 1 拍）")
    if getattr(a, "self_state_v2", False) and S is not None and S.ndim == 2 \
            and S.shape[1] > 38:
        # ★ 2026-11-13（第十九章）：直接打分布，比「改过多少帧」更有用 ——
        #   如果某一档为 0，说明判据在真实语料里没命中（第十七章那类静默失效）。
        _ss2 = S[:, 38]
        _vals, _cnts = np.unique(_ss2, return_counts=True)
        _dist = {float(v): int(c) for v, c in zip(_vals, _cnts)}
        print("[bc_atk] --self-state-v2：idx38 四档分布 %s（0 自由/1 受击/2 倒地/3 后摇%s）"
              % (_dist, "；--ss2-no-busy 已把后摇并回 0" if getattr(a, "ss2_no_busy", False) else ""))
        if len(_dist) <= 1:
            print("[bc_atk] ★ 警告：self_state 只有 1 档 —— 判据没生效，检查 why 字段与 age")
    print("[bc_atk] 分组 %d 个（文件名#局号）；训练/评估按分组切分，避免相邻帧泄漏"
          % len(set(G)))
    if K > 1:
        # 堆叠后超参不再是 [DIM]，而是 K 段拼起来：[DIM]*K。
        # 只用**最新那一帧**（最后一段）做统计，才有可比性。
        tail = S[:, DIM * (K - 1):]
        print("[bc_atk] 维度 %d = %d × %d（帧堆叠 K=%d）" % (OUT_DIM, DIM, K, K))
        if a.use_obs35:
            print("[bc_atk] 最末帧 CD 就绪均值 %s"
                  % np.round(tail[:, STATE_DIM:STATE_DIM + 10].mean(axis=0), 2).tolist())
            print("[bc_atk] 最末帧替身就绪位均值 %.3f" % float(tail[:, 34].mean()))
    elif _obs82 or _obs76:
        _tag = "obs82 = obs76 + 秘卷 6 维" if _obs82 else "obs76 = obs52 + 忍者 24 维"
        print("[bc_atk] 维度 %d（%s；缺该字段丢弃 %d）" % (DIM, _tag, skip_no34))
        # ★ 2026-12-13 04:5x 修：位号按**逐侧**排布（obs_ninja 的 v = vs + vo + cross）：
        #   s: 52..61（7 CD + reach_med + reach_p90 + grab）、o: 62..71、跨侧: 72..75。
        print("[bc_atk] 52..61 我方（7 CD + reach_med/p90/grab）均值 %s"
              % np.round(S[:, 52:62].mean(axis=0), 3).tolist())
        print("[bc_atk] 62..71 对手（同上）均值 %s"
              % np.round(S[:, 62:72].mean(axis=0), 3).tolist())
        print("[bc_atk] 72..75 跨侧 gap/reach_diff/dash 均值 %s"
              % np.round(S[:, 72:76].mean(axis=0), 3).tolist())
        print("[bc_atk] 52..75 唯一值个数 %s"
              % [len(set(np.round(S[:, 52 + i], 4).tolist())) for i in range(24)])
        if _obs82:
            print("[bc_atk] 76..81 携带秘卷（s_cd/s_dmg/s_ctrl, o_cd/o_dmg/o_ctrl）均值 %s"
                  % np.round(S[:, 76:82].mean(axis=0), 3).tolist())
            print("[bc_atk] 76..81 唯一值个数 %s"
                  % [len(set(np.round(S[:, 76 + i], 4).tolist())) for i in range(6)])
    elif _obs52:
        # obs52 = obs42(0..41) ++ 判定框 10 维(42..51)。整段报均值，
        # 便于一眼看出「判定框位是不是恒为常数」（那说明采集期 obs_hit 没取到）。
        print("[bc_atk] 维度 %d（obs52 = obs42 + 判定框 10 维；缺该字段丢弃 %d）"
              % (DIM, skip_no34))
        print("[bc_atk] 后 10 位（判定框）均值 %s"
              % np.round(S[:, 42:52].mean(axis=0), 3).tolist())
        print("[bc_atk] 后 10 位唯一值个数 %s"
              % [len(set(np.round(S[:, 42 + i], 4).tolist())) for i in range(10)])
    elif getattr(a, "use_obs44", False):
        # obs44 = obs34(0..33) + 对手 10 位(34..43)，不是 obs40/42 的扩展维。
        # 报一下前 10（我方 CD）与后 10（对手 CD）的均值，便于一眼看出「对手位是不是全 0」
        # —— 全 0 说明采集期 `cd_bits_from_snap(snap,'opp')` 没拿到，不是模型问题。
        print("[bc_atk] 维度 %d（obs44：24 + 我方10 + 对手10；缺 obs44 丢弃 %d）"
              % (DIM, skip_no34))
        print("[bc_atk] 我方 CD 就绪均值 %s"
              % np.round(S[:, STATE_DIM:STATE_DIM + 10].mean(axis=0), 2).tolist())
        print("[bc_atk] 对手 CD 就绪均值 %s"
              % np.round(S[:, STATE_DIM + 10:STATE_DIM + 20].mean(axis=0), 2).tolist())
    elif a.use_obs42 or a.use_obs40:
        # ★ 2026-11-08 修：这一段原来落在 `elif a.use_obs35` 里，而 obs40/obs42
        #   会同时置位 use_obs35，于是把 v[34] 当成「替身就绪位」打印。
        #   在 obs40/obs42 里 v[34] 其实是第一个扩展维 opp_prot（0~3），
        #   实测均值 1.007，看上去像「超出 0/1」的数据错误，其实是报错行错位。
        #   替身就绪位只在 obs35 里位于 34；obs34 本来就只有 34 个元素（下标 0..33）。
        print("[bc_atk] 维度 %d（%s；缺该字段丢弃 %d）" % (DIM, KEY, skip_no34))
        print("[bc_atk] 后 10 位（CD 就绪）均值 %s"
              % np.round(S[:, STATE_DIM:STATE_DIM + 10].mean(axis=0), 2).tolist())
        try:
            import obs_ext as _OE
            names = _OE.EXT8_NAMES if DIM >= 42 else _OE.EXT6_NAMES
            tail = S[:, 34:34 + len(names)]
            print("[bc_atk] 扩展维均值 %s"
                  % {n: round(float(tail[:, i].mean()), 3) for i, n in enumerate(names)})
        except Exception as e:
            print("[bc_atk] 扩展维统计失败 %s" % e)
    elif getattr(a, "use_obs_sub", False):
        # ★ obs43 = obs35 ++ 子技能 8 维。统计必须打「非零率 / 唯一值 / flip」，
        #   否则一列常量会被当成「加了有效维度」（见 skills/naruto-ai-obs-contract-repair）。
        print("[bc_atk] 维度 %d（obs43 = obs35 ++ 子技能/派生技 8 维；缺 obs35 丢弃 %d）"
              % (DIM_OUT, skip_no34))
        _base = DIM + DERIV
        _sub = S[:, _base:_base + OS.SUB_DIM]
        print("[bc_atk] 子技能 8 维（%s）" % ", ".join(OS.SUB_NAMES))
        _nzr = (np.abs(_sub) > 1e-9).mean(axis=0)
        print("[bc_atk]   非零率 %s" % np.round(_nzr, 3).tolist())
        _uniq = [len(np.unique(_sub[:, k])) for k in range(_sub.shape[1])]
        print("[bc_atk]   唯一值 %s" % _uniq)
        _rowuniq = len(set(map(tuple, np.round(_sub, 3).tolist())))
        print("[bc_atk]   8 维组合唯一行 %d/%d = %.1f%%（判据 >5%%）"
              % (_rowuniq, len(_sub), 100.0 * _rowuniq / max(1, len(_sub))))
        if _rowuniq < 0.05 * len(_sub):
            print("[bc_atk] ★ 警告：子技能 8 维几乎是常量 —— 这批语料可能没有 cds 字段"
                  "（teach-*.jsonl 就没有），等于白加 8 列")
    elif a.use_obs35:
        print("[bc_atk] 维度 %d（obs35：24 基础 + 10 CD 位 + 1 替身就绪位；缺 obs35 丢弃 %d）"
              % (DIM, skip_no34))
        print("[bc_atk] 后 10 位（CD 就绪）均值 %s"
              % np.round(S[:, STATE_DIM:STATE_DIM + 10].mean(axis=0), 2).tolist())
        print("[bc_atk] 替身就绪位（v[34]）均值 %.3f" % float(S[:, 34].mean()))
    elif a.use_obs34:
        print("[bc_atk] 维度 %d（obs34：24 基础 + 10 CD 就绪位；缺 obs34 丢弃 %d）"
              % (DIM, skip_no34))
        print("[bc_atk] 后 10 位（CD 就绪）均值 %s"
              % np.round(S[:, STATE_DIM:].mean(axis=0), 2).tolist())
    hist = {}
    for x in A:
        hist[int(x)] = hist.get(int(x), 0) + 1
    print("[bc_atk] 动作分布 %s" % dict(sorted(hist.items())))
    base = max(hist.values()) / float(len(A))
    # ★ 2026-11-09：reward 爆炸统计（R_WIN=200 vs 普通步 ±2，差两个数量级）
    _hi = int((R > 50).sum())
    if _hi:
        print("[bc_atk] reward>50 的样本 %d 条（%.2f%%）—— 主要是击杀 R_WIN=200"
              "，与普通单步差 2 个数量级，PPO 的 advantage 会被它主导"
              % (_hi, 100.0 * _hi / max(1, len(R))))
    print("[bc_atk] dones=1 的样本 %d 条（%.2f%%，应为局数附近）"
          % (int(D.sum()), 100.0 * float(D.sum()) / max(1, len(D))))
    print("[bc_atk] 多数类基线 acc = %.3f   动作种类 = %d" % (base, len(hist)))

    os.makedirs(os.path.dirname(a.out), exist_ok=True)
    np.savez_compressed(a.out, states=S, actions=A, rewards=R,
                        next_states=S2, dones=D, usable=U, groups=np.asarray(G))
    # ★ 元数据侧车：写 <out>.meta.json（npz 里只有数组、没有口径，此前多次
    #   「静默失效」（如 col38 口径用错）都是因为口径没随文件落地）。
    #   flags 记录本次运行全部实际开关，代码版本取 git 短哈希（NA 非 git 仓库
    #   时为 null），见 runtime/ds_meta.py。
    try:
        import sys as _sys
        _rt = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                           "runtime")
        if _rt not in _sys.path:
            _sys.path.insert(0, _rt)
        import ds_meta as _DM
        _flags = {
            "use_obs34": bool(a.use_obs34), "use_obs35": bool(a.use_obs35),
            "use_obs40": bool(a.use_obs40), "use_obs42": bool(a.use_obs42),
        "use_obs44": bool(getattr(a, "use_obs44", False)),
        "use_obs52": bool(getattr(a, "use_obs52", False)),
        "use_obs76": bool(getattr(a, "use_obs76", False)),
        "use_obs82": bool(getattr(a, "use_obs82", False)),
        "use_obs_sub": bool(getattr(a, "use_obs_sub", False)),
            "use_obs50": bool(getattr(a, "use_obs50", False)),
            "hist": bool(a.hist), "hist_coarse": bool(a.hist_coarse),
            "hist_move": bool(a.hist_move), "stack": int(a.stack),
            "self_state_v2": bool(a.self_state_v2), "ss2_no_busy": bool(a.ss2_no_busy),
            "keep_still": bool(a.keep_still), "keep_move": bool(a.keep_move),
            "hitstun_fix": bool(a.hitstun_fix),
            "hitstun_lo": int(a.hitstun_lo), "hitstun_hi": int(a.hitstun_hi),
            "move_fix": bool(getattr(a, "move_fix", False)),
            "move_fix_eps": float(getattr(a, "move_fix_eps", 0.05)),
            "allow_takeover": bool(a.allow_takeover),
        }
        _DM.write_npz_meta(a.out, flags=_flags,
                           glob=a.glob, files_list=a.files, only=a.only,
                           exclude=a.exclude)
    except SystemExit:
        raise
    except Exception as _e:
        raise SystemExit("[bc_atk] 写 npz 元数据侧车失败：%s" % _e)
    print("[bc_atk] 写出 %s" % os.path.abspath(a.out))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
