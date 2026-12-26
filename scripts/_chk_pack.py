# -*- coding: utf-8 -*-
"""校验交付包：既查文件在不在，也查**代码/文档内容**对不对。

为什么需要这个：`pack_deliver.py` 的 include 规则是按扩展名/大小过滤，
一次误改白名单就可能把「结论依赖的脚本」静默漏掉（第十七章的 `h9c` 就差点漏了）。
所以每个结论都配一条内容断言，路径一律写包内完整前缀。

用法：py -u _chk_pack.py <zip 路径>
"""
import sys
import zipfile

# (包内路径, [必须出现的内容片段...])
CHECKS = [
# ── 第四十七章（Round 33：combo_len_for 的几何误判）──────────────
("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
    "## 四十七、", "### 47.1", "### 47.5", "### 47.7", "### 47.9",
    "combo_len_for", "st_opp_walled", "_my_room_back",
    "0.01134", "0.00556", "0.49 倍", "8.5 倍", "10.64%",
]),
("naruto-ai/runtime/autoplay.py", [
    "st_opp_walled", "_my_room_back", "GATE_COMBO_N", "SKILL_GATE",
]),
("naruto-ai/.tmp/h47_perpress.py", ["sum(cn)", "每按一下", "perpress"]),
("naruto-ai/.tmp/h47_press2.py", ["summon_enemy", "ATTACK_GAP", "每按"]),
("naruto-ai/.tmp/h47_fix_wall.py", ["st_opp_walled", "combo_len_for", "ast.parse"]),

# ── 第四十八章（Round 33：三条判据取代每命中伤害）────────────────
("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
    "## 四十八、", "### 48.1", "### 48.6", "### 48.9",
    "E1 效率", "E2 收益", "E3a", "E3b", "E3c",
    "13.7 倍", "2.3s", "9.6s", "31.4s", "hold_space",
]),
("naruto-ai/.tmp/h48_final.py", ["TICK_SEC", "move_pct", "kills"]),
("naruto-ai/.tmp/h48_why.py", ["def kind", "attack", "still"]),
("naruto-ai/.tmp/h48_revert_holdgap.py", ["hold_space", "回滚"]),
("naruto-ai/docs/REAL_CD_FINDINGS.md", ["CD"]),

    # ── 第十七章：静默失效 + 接管通路 ────────────────────────────
    ("naruto-ai/runtime/autoplay.py",
     ["AID_NAME.setdefault(8", "BC_TAKEOVER", "and not BC_TAKEOVER",
      "if nm != \"sub\"", "_BC_FOLDED", "_pred_in"]),
    ("naruto-ai/train/build_bc_atk.py",
     ["--hitstun-fix", "_hitstun_age", "hs_fixed", "--keep-still"]),
    ("naruto-ai/runtime/fold_map.py", ["def unfold", "selfcheck"]),
    ("naruto-ai/train/train_bc_num.py", ["--fold-actions", "fold.json", "n_cls = 17"]),

    # ── 第十八章：受击标签（本轮新增）────────────────────────────
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 十八、", "### 18.2", "### 18.5", "### 18.7",
      "|Δ|/2se = 0.17", "59.7%", "7.3%", "--hitstun-fix",
      "838", "1.63%"]),
    ("naruto-ai/HANDOFF_1112B.md",
     ["优先级 0：", "self_state v2", "8.2 倍", "AID_NAME", "18.5"]),

    # ── 第十九章：self_state v2（把 age 变成可观测输入）────────────
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 十九、", "### 19.14", "### 19.15", "### 19.16",
      "### 19.17", "### 19.18", "### 19.19",
      "135.1", "5.6", "67.7%", "学到了条件规则",
      "self_state_level_v2", "只占 4.5%", "34.2%", "幻影", "cond_metrics"]),
    ("naruto-ai/runtime/obs_ext.py",
     ["SS2_HURT", "SS2_DOWN", "self_state_level_v2", "I_SELF_STATE"]),
    ("naruto-ai/runtime/autoplay.py",
     ["_hs_age", "_SELF_BUSY", "self_age=_SELF_AGE"]),
    ("naruto-ai/train/build_bc_atk.py",
     ["--self-state-v2", "BUSY_WHY", "_self_state_v2_col", "_apply_ss2"]),
    ("naruto-ai/.tmp/cond_metrics.py",
     ["hs_atk_rate", "near_atk_rate", "far_atk_rate"]),
    ("naruto-ai/.tmp/ab_ss2.py", ["噪声底"]),
    ("naruto-ai/.tmp/h19_offline_ss2.py",
     ["buckets", "条件规则成立", "I_SS2"]),

    # ── 结论复现所需的脚本（少一个就等于只有结论没有证据）────────
    ("naruto-ai/.tmp/ab_hs.py", ["受击自由拍", "每拍", "hitstun_free"]),
    ("naruto-ai/.tmp/h9n_stats.py", ["2se"]),
    ("naruto-ai/.tmp/h9l_offline_hitstun.py", ["hitstun"]),
    ("naruto-ai/.tmp/h9m_online_detail.py", ["hitstun-free"]),
    ("naruto-ai/.tmp/_cnt_hs.py", ["\u53ef\u6539\u6807"]),
    ("naruto-ai/.tmp/v15_check.py", ["PolicyNet"]),
    ("naruto-ai/.tmp/h9c_under_attack.py", ["under_attack"]),
    ("naruto-ai/.tmp/h9d_hitstun.py", ["age"]),
    ("naruto-ai/.tmp/h9k_why_age.py", ["why"]),
    ("naruto-ai/.tmp/h9g_airborne.py", ["\u6ede\u7a7a"]),
    ("naruto-ai/.tmp/h9h_air_proxy.py", ["precision"]),
    ("naruto-ai/.tmp/h9i_move_lag.py", ["lag"]),
    ("naruto-ai/.tmp/take_lag.py", ["prev_bc"]),
    ("naruto-ai/.tmp/pool_summary.py", ["2σ"]),

    # ── 第二十章：无尽火力到底在训练什么（用户 m14500 的追问）──────
    #   这一章的结论全靠「真 CD 采集 + 条件熵 + 依赖性检验」三件事，
    #   少任何一个脚本，读者就只能相信数字、不能自己复现。
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十、", "### 20.4", "### 20.7", "### 20.8",
      "### 20.10", "### 20.11", "### 20.12",
      "1.462", "0.421", "3.5 倍", "4.48", "0.265",
      "_flush", "inf_fire",
      # ★ 2026-11-13 修正版 20.11：CDMAP 错位 bug 与掩码四路对照
      "20.11.1 错在一张三处不一致的表",
      "20.11.5 那奥义为什么被乱放",
      "cd_only` 与 `base` 逐位相同",
      "CD 门控的净贡献是 +0.0000",
      "33.6%", "43.1%", "20.9%",
      # ★ 2026-11-13 20.11.7：A 表第三层自检 —— 8.7%~40.6% 全来自接管批次
      "20.11.7 A 表的第三层自检",
      "gap==1",
      "专家组在全部 7 份数据上都是 0.0%",
      "第三个后果",
      # 作废声明的反向断言：旧数字不能再以「实测结论」出现
      ]),
    ("naruto-ai/prog/cd_takeover_check.py",
     ["TAKEOVER_TAGS", "gap==1", "cd_takeover_check"]),
    ("naruto-ai/prog/mask_matrix.py", ["CD_SKILLS", "I_CD_BASE", "band"]),
    ("naruto-ai/prog/mask4.py", ["ban_ult", "cd_only", "ban_both", "orbs\u786c\u95e8"]),
    ("naruto-ai/prog/ult_gap.py", ["[Q1]", "[Q2]", "[Q3]"]),
    ("naruto-ai/prog/cd_maptest.py", ["A\u8868", "B\u8868"]),
    ("naruto-ai/train/_chk_cd_reliance.py",
     ["from obs_contract import CD_SKILLS", "A2CD", "\u6807\u7b7e(\u4e13\u5bb6)\u81ea\u8eab\u672a\u5c31\u7eea"]),
    ("naruto-ai/.tmp/cd_mi.py", ["H(a|dist,CD)", "bands"]),
    ("naruto-ai/.tmp/rdy_scan.py", ["就绪"]),
    ("naruto-ai/.tmp/cd_calib.py", ["就绪"]),
    ("naruto-ai/.tmp/cd_pair_audit.py", ["IDX"]),
    ("naruto-ai/.tmp/orbs_after_fix.py", ["idx3"]),
    ("naruto-ai/.tmp/_orbresp.py", ["orbs"]),
    ("naruto-ai/train/_chk_orbs2.py", ["orbs_o"]),
    ("naruto-ai/runtime/autoplay.py", ["orbs_o", "\u4fdd\u6301\u539f\u503c"]),

    # ── 第二十一章：`self_state` 其实是标签泄漏（H10 的三次自我纠错）──────
    #   这一章的核心是「三个 seed 同号 + 超参必须对齐」，所以断言要覆盖：
    #   ① 配对表的三个 seed 数字；② 反解出来的 h²+76h+28 与 85020；
    #   ③ v38 泄漏的相关系数与 hold_cast 占比；④ 「错开一拍不够」这条否证。
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十一、", "21.0 原始假设 H10", "21.4 真正找到的东西",
      "21.6 训练配方必须对齐", "21.7 配对 A/B 结果",
      "21.8 v38 该「删」还是该「错开一拍」", "21.9 结论表",
      "h\u00b2 + 76h + 28", "85020", "--hidden 256 --val-split 0.2",
      "-0.1011", "+0.2445", "0.0068", "+0.2390", "+0.2549",
      "1949/1949", "hold_cast", "13.1%", "0.5036", "29.0%", "0.83%",
      "错开一拍就够", "0.2758"]),
    # 生成 _nl 数据集的脚本：这是整章 A/B 的数据前提
    ("naruto-ai/.tmp/h10_mknl.py", ["np.where", "v18nf_nl", "v19rcd2_nl"]),
    # 配对 A/B 训练驱动：h²+76h+28 的反解与「两组同超参」都在这里
    ("naruto-ai/.tmp/h10_ab_run.py", ["85020", "hidden", "val-split", "h^2 + 76h + 28"]),
    ("naruto-ai/.tmp/h10_ab_eval.py", ["SIGMA_PAIR", "TWO_SIGMA", "OOD"]),
    # 错位实验：否证「不重训改一列就够」
    ("naruto-ai/.tmp/h10_shift.py", ["shift_col", "zero_col", "I_SS2"]),
    ("naruto-ai/.tmp/h10_final.py", ["SIGMA_PAIR", "seed"]),
    # 建集端的去泄漏开关
    ("naruto-ai/train/build_bc_atk.py", ["--ss2-no-busy", "ss2_no_busy", "drop_busy"]),

    # ── 第二十二章：v38 去泄漏(H11)、--files 复现性、prev_act bug 与 --hist-move(H12)
    #   三条必须钉死的证据：
    #   ① --files 显式清单（复现性，--glob 语义随目录变化）
    #   ② H11 3 臂 × 3 seed：ID_bal +0.0259 / OOD_top1 +0.0676 均破 2σ
    #   ③ prev_act 的 bug：70746/194923=36.3% 是 move 自己，修后 gap 中位 1→14 帧
    #   ④ H12 --hist-move 9 维：留出 top1 +0.0959 / move +0.1694 / OOD bal +0.1239
    #   已作废：旧 §22.5「move 粘性 0.725」（那是 bug 的自指涉产物）
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十二、", "22.0 本章三句话", "22.3 H11 结果", "22.4 换尺子",
      "22.5 一个 bug 让整节结论作废", "22.5.2 它是怎么被发现的",
      "22.5.3 三条独立证据", "22.5.4 作废的整张表",
      "22.6 修好之后真正的问题", "22.6.1 状态转移分解", "22.6.2 H12 假设",
      "22.7 落地 --hist-move 与配对 A/B", "22.7.2 结果", "22.7.3 代价在哪",
      "22.8 本章可复用的结论", "22.9 待办",
      "22.10 22.9 待办 1 的答案", "22.10.3 按",
      "22.10.5 下一步", "22.10.6 一个必须记住的口径教训",
      "0.556", "0.664", "0.673", "0.163", "0.056",
      "+0.1037", "+0.0908", "+0.0259", "+0.0676", u"\u22120.0778",
      "+0.1239", "+0.1128", "+0.1680", "+0.0959", "+0.1694",
      u"\u22120.0134", "0.2111", "2.6×",
      "70746", "194923", "36.3%", "14 帧", "0.897", "0.704",
      "0.5626", "MOVE_MIN_TICKS", "--hist-move", "--ss2-no-busy",
      "0.5871", "0.4090", "0.2283", "0.4221"]),
    # 复现性基础设施：--files 参数与两份清单
    ("naruto-ai/train/build_bc_atk.py",
     ["--files", "import io", "--hist-move", "_hmv_last", "HM"]) ,
    ("naruto-ai/.tmp/v18nf_files.txt", ["teach-"]),
    ("naruto-ai/.tmp/realcd_files.txt", ["realcd"]),
    # H11 主实验：三臂 × 3 seed，超参必须写死在脚本里
    ("naruto-ai/.tmp/h11_run.py", ["_h11nl70", "--hidden", "256", "0.2"]),
    # 换尺子：两个视图（all / atkon）
    ("naruto-ai/.tmp/h11_cv.py", ["atkon", "视图 all", "folds_by_group"]),
    # 3 seed 历史口径配对（干净的 17 类：重映射到 0..16）
    ("naruto-ai/.tmp/h12_atk_cv.py",
     ["remap", "0..16", "SIGMA", "nl70", "base42", "KFOLD"]),
    # move 几何三段证据 + 两条否证 + 一条反事实
    ("naruto-ai/.tmp/h11_movegeom.py", ["DIR_UV", "dir_facing", "I_REL_COS"]),
    ("naruto-ai/.tmp/h11_movegeom2.py", ["toward", "away", "上界"]),
    ("naruto-ai/.tmp/h11_lag.py", ["lag", "同组内"]),
    ("naruto-ai/.tmp/h12_fold3.py", ["TVD", "fold_rel", "相对偏移"]),
    ("naruto-ai/.tmp/h12_gapcf.py", ["GAP_I", "gap 强制", "跟随"]),
    ("naruto-ai/.tmp/h12_drop.py", ["HIST_OFF", "HIST_N", "p_drop", "PVALS"]),
    # per-class 诊断（move 塌陷的表就从这里来）
    ("naruto-ai/.tmp/h11_perclass.py", ["NAMES", "跨分布差", "★短板"]),
    # ★ H12 新增：bug 的发现证据、修复验证、以及 --hist-move 的配对 A/B
    ("naruto-ai/.tmp/h13_movefix.py",
     ["prev_act", "混合预测器", "纯几何", "HIST_OFF"]),
    ("naruto-ai/.tmp/h12_movehist.py", ["prev_move", "同号", "冲突"]),
    ("naruto-ai/.tmp/h12_movehist2.py",
     ["方向→方向", "still→方向", "top2", "prev_move", "几何 top2"]),
    ("naruto-ai/.tmp/h12_ab.py",
     ["H12_EPOCHS", "move_macro", "split_group", "hm79", "nl70fix"]),
    ("naruto-ai/.tmp/h12_valpc.py",
     ["split_group", "留出集上的配对 Δ", "per_class"]),
    ("naruto-ai/.tmp/h12_atkc1c2.py",
     ["prev_move", "pred∈move", "H12-a", "TARGETS"]),

    # === 第二十三章（2026-11-13 晚）：--hist-move 上线 + 三个口径 bug 的连锁清算 ===
    #   注意负号是 Unicode U+2212（文档里用的是数学减号），写 ASCII "-" 会 FAIL
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十三、", "23.0 三句话",
      "23.1 落地", "23.2 bug A", "23.3 bug B",
      "23.4 干净口径下的配对 A/B", "23.5 推翻 22.10", "23.6 历史口径重测",
      "23.7 收口", "23.8 2×2 拆解", "23.9 钉死那 0.0778",
      "23.10 但这 0.0778 的机制", "23.11 假说被自己的数据推翻",
      "23.12 但绝对分不能跨训练预算对照", "23.13 本章可复用的结论",
      # 干净配对 A/B 的关键数字
      "+0.1000", "+0.0767", "+0.1418", "+0.1722", "+0.0708", "+0.1668",
      u"\u22120.0451", u"\u22120.0091", u"\u22120.0355", u"\u22120.0539",
      # 两个 bug 的规模
      "70746", "73329", "37.62%", "57 行",
      # 泄漏机制四轮反事实
      "0.5568", "0.995", "0.509", "bin2", "shuf", "precision = 1.000",
      # 泄漏代价实测（h13m）
      "+0.0683", "+0.0672", "+0.0909", u"\u22120.0033",
      "v13pure", "17 帧", "4 帧", "1 / 类数",
      # 选择泄漏 + 预算对照（h13n / h13o）
      "+0.0059", "+0.0032", "+0.0044", "0.4813", "0.4703", "0.5042",
      # 脚本名（章节里指明载体）
      "h13l_leakmetric", "h13m_leakcost", "h13n_selleak", "h13o_repro"]),
    # 79 维上线通路：三档维度必须由一个函数决定，不能在调用方写 if/else
    ("naruto-ai/runtime/bc_actor.py",
     ["MV_DIM", "OBS79_DIM", "prev_move", "move_hist", "build_obs79", "build_in"]),
    ("naruto-ai/runtime/autoplay.py", ["build_in", "_mv_cur"]),
    # 两个 bug 的修复点
    ("naruto-ai/train/build_bc_atk.py",
     ["_hmv_last", "--hist-move", "--ss2-no-busy", "--files"]),
    # 本轮四个新分析脚本
    ("naruto-ai/.tmp/h13l_leakmetric.py",
     ["auc_binary", "non2", "is_ult", "ULT"]),
    ("naruto-ai/.tmp/h13m_leakcost.py",
     ["const0", "bin2", "total", "rest", "TARGETS"]),
    ("naruto-ai/.tmp/h13n_selleak.py", ["sel", "fixed", "膨胀"]),
    ("naruto-ai/.tmp/h13o_repro.py", ["250", "BATCH", "TARGET", "const0_sel"]),
    # 第二十四章：把 79 维接上线时撞上的两个静默失效 + 上线口径量不出差异
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十四、", "24.0 三句话", "24.1 摇杆卡槽", "24.2 `self_state` 的第 11 个静默失效",
      "24.3 修完之后的 A/B", "24.3.1 一个必须记住的负结果", "24.4 可复用结论",
      # 摇杆卡槽的证据链
      "0.7026 → -7.5774", "79 × 2", "stick_reset", "prepare()", "self.inject",
      # self_state 口径错位
      "98.9%", "193091", "SS2_NO_BUSY", "drop_busy", "--ss2-busy",
      # 4 批配对：全部不显著 + stick 唯一 4/4 同向
      u"\u22121.51", "2σ 10.19", u"\u221237.50", "4/4", "≈ 26", "9.4 万拍"]),
    # 两个静默失效的修复点（线上侧）
    ("naruto-ai/runtime/obs_ext.py",
     ["drop_busy", "self_state_level_v2", "SS2_NO_BUSY" if False else "SS2_RECOVER"]),
    ("naruto-ai/runtime/autoplay.py",
     ["SS2_NO_BUSY", "--ss2-busy", "env._act.send(\"reset\")", "if self.act is not None"]),
    # 上线 A/B 的两个载体
    ("naruto-ai/.tmp/h14_ab4.py", ["BATCHES", "per_hit", "per_tick", "2.0 * sd"]),
    ("naruto-ai/.tmp/h14_audit.py", ["col38", "self唯一", "stick_reset"]),

    # ★ 第二十五章：时间留出第一次成立 + 泄漏跨时间仍值分（2026-11-14 凌晨）
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十五、时间留出：验收第二条第一次成立",
      "### 25.0 三句话", "### 25.1 本轮起点", "### 25.2 H15 假设",
      "### 25.3 时间留出切分", "### 25.4 四臂数据集",
      "### 25.5 结果", "### 25.6 验收第二条的判据",
      "### 25.7 两个补算", "### 25.8 第三个后果的收尾",
      "### 25.9 本轮可复用的结论", "### 25.10 待办",
      # 时间留出主表：两项贡献可加
      "+0.0880", "0.0158", "+0.0287", "+0.0593", "+0.187", "+0.089",
      "+0.0865", "+0.1525", "+0.1511",
      # 泄漏在时间留出上仍然值分（反直觉，必须留证）
      "+0.0669", "0.0174",
      # 干净 79 维反超带泄漏的历史口径
      "+0.0211", "+0.0804", "+0.1166",
      # 绝对水平的四个臂
      "0.1944", "0.5909", "0.4465", "0.1733", "0.1064",
      # 切分与规模
      "88 个", "22 个", "19 个", "147372", "47551", "46590",
      # 嵌套自检救了一次无效 A/B
      "np.array_equal(s42, s70[:, :42])",
      # TAKEOVER_TAGS 补登记：子串语义、避免"修自己的审计脚本"
      "TAKEOVER_TAGS", "any(t in basename)", "v18nf 基线本身是干净的",
      # 判据 D 主动记为失败，不偷偷改掉
      "D 失败不该当缺陷", "保留这条失败记录",
      # 「不是记忆，是趁手的偏门」这句定义
      "它不是记忆，是"]),
    # 四臂构建器必须有嵌套自检（上一轮 bug B 的守门）
    ("naruto-ai/.tmp/h15_build.py",
     ["array_equal", "t42raw", "ss2-no-busy", "hist-move"]),
    # 主表与配对统计
    ("naruto-ai/.tmp/h15_time.py",
     ["ARMS", "t42raw", "val_in_train", "move_macro", "2.0 * sd"]),
    ("naruto-ai/.tmp/h15_verdict.py",
     ["FAIL", "PASS", "2σ", "绝对值"]),
    ("naruto-ai/.tmp/h15_extra.py",
     ["t42raw", "泄漏值多少分", "反超带泄漏口径"]),
    ("naruto-ai/.tmp/h15_takeover_audit.py",
     ["TAKEOVER_TAGS", "missing", "stale", "wrong"]),
    ("naruto-ai/.tmp/h15_split_files.py",
     ["past", "future", "assert"]),

    # ★ 第二十六章：prev_move 的正反馈自锁（离线涨 0.10、线上负收益）
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十六、离线涨 0.10 的 9 维",
      "### 26.0 三句话", "### 26.1 为什么这一轮才看得见",
      "### 26.2 H16 假设与它被否证的部分",
      "### 26.3 正式数据", "### 26.4 机制",
      "### 26.5 为什么离线完全看不见",
      "### 26.6 三个可选的修法",
      "### 26.7 本轮可复用的结论", "### 26.8 待办",
      # 线上实测：两臂与配对 Δ
      "74.4%", "38.2%", "7.8%", "23.9%",
      "11.82", "5.33", "197", "57", "92.3%", "55.6%",
      u"\u221243.67", "7.23", u"\u22120.353", "0.1994", "14.47",
      "+102.67", "1.3897", "0.3304", "964", "1272",
      # 指标连续两次骗人：先恒定、再触底
      "18 局里 18 次触底",
      # L3 被否证反而把机制说准了
      "L3 被否证",
      # 外生 vs 内生这条定义
      "外生变量", "内生变量"]),
    # 26.4 的四条判据载体
    ("naruto-ai/.tmp/h16_loop.py",
     ["run_mean", "run_max", "after_long", "长段"]),
    # 26.3 的逐局拆解
    ("naruto-ai/.tmp/h16_detail.py",
     ["REACH", "per_ep", "hp_o_min", "被打死"]),
    ("naruto-ai/.tmp/h16_ab.py",
     ["--enemy-atk", "bc-takeover", "hp_min"]),
    ("naruto-ai/.tmp/h16_reach.py",
     ["REACH", "reach_ok", "射程"]),
    # ★ 第二十七章：种子方差推翻第二十六章的架构级结论
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十七、",
      "### 27.0",
      "### 27.4b",
      "### 27.4c",
      "### 27.5",
      "### 27.7",
      "### 27.9",
      # 家族级比较（F1 五项全不显著）
      "17.44", "17.06", "18.10",
      "11.03", "12.69", "10.63",
      "+10.51", "+10.59",
      # 种子方差把 Δcast 定性为运气
      "18.00", "16.00",
      # F1 的结论
      u"\u4e0d\u6210\u7acb", "被否证",
      # 路径依赖线索
      u"\u8def\u5f84\u4f9d\u8d56",
      # 五条可复用
      u"\u7ec4\u5185\u6781\u5dee\u662f\u7ec4\u95f4\u5dee\u7684\u56db\u500d"]),
    ("naruto-ai/.tmp/h17b_seeds.py", ["seed", "出招", "极差"]),
    ("naruto-ai/.tmp/h18_metric.py",
     ["CD_SKILLS", "I_CD_BASE", "cast_rate", "quality", "reach_ok"]),
    ("naruto-ai/.tmp/h18b_family.py", ["se =", "family", "F1", "极差"]),
    ("naruto-ai/.tmp/h17_final.py", ["P1", "P2", "P3", "move_macro"]),
    ("naruto-ai/.tmp/h17_stage1.py", ["relabel", "MOVE", "mix"]),
    ("naruto-ai/.tmp/h17_online.py", ["--enemy-atk", "bc-takeover", "run_mean"]),
    # ★ 第二十八章：五个假设否证 + F 检验成立 + 机制猜测也被否证
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十八、",
      "### 28.0 三句话",
      "### 28.1 先说不成立的那五个",
      "### 28.2 真正的信号",
      "### 28.3 正式检验",
      "### 28.4 这一条把前面几章统一了",
      "### 28.5",
      "### 28.6",
      "### 28.7",
      "### 28.8 可复用结论",
      "### 28.9",
      "### 28.10",
      "### 28.11",
      "### 28.12",
      "### 28.13",
      # 28.13 的自查：两个 bug 让 F 从 2.124 虚增到 9.047
      "F = 9.047", "F = 1.767", "F = 2.150", "5.462",
      # F 检验三个数
      "F = 2.124", "0.02346", "0.01104", "dof 22", "p \u2248 0.000",
      # 两场景比值
      "1.734", "1.797", "1.52",
      # 五个否证的实测值
      u"\u22120.070", "+0.139", "+0.151", "0.550",
      # 逐局序列的可复现证据
      "75.7", "66.3", "0.181", "0.085",
      # 代价算术
      u"\u6c60\u5316\u7ec4\u5185\u6b8b\u5dee",
      # 28.9 的闭环结果
      "16.83%", "48.52%", "30.53%", "61.60%", "0.00%",
      "5.06%", u"\u22120.46 pt", "R1",
      "100.00%",
      # 必须收回的措辞
      u"\u4e0d\u662f\"79 \u7ef4\u66f4\u5dee\"\uff0c\u662f\"79 \u7ef4\u66f4\u4e0d\u7a33\"",
      # \u673a\u5236\u731c\u6d4b\u88ab\u5426\u8bc1
      u"\u5df2\u6d4b\uff0c\u88ab\u5426\u8bc1",
      # \u771f CD \u4ece\u7b2c\u4e8c\u5341\u7ae0\u6302\u5230\u73b0\u5728
      u"\u4ece\u7b2c\u4e8c\u5341\u7ae0\u6302\u5230\u73b0\u5728\u56db\u7ae0\u4e86"]),
    ("naruto-ai/.tmp/h18_sd_test.py", ["tag_resid", "F ", "p<", "var79"]),
    ("naruto-ai/.tmp/h28_flip.py", ["MV_OFF", "C_self", "flip", "onehot"]),
    ("naruto-ai/.tmp/h28_loop.py", ["chain_prev", "ROUNDS", "不动点", "出招率"]),
    ("naruto-ai/.tmp/h28_varwatch.py",
     ["load_tag", "resid", "upper_p", "loc.self", "min_rows"]),
    ("naruto-ai/.tmp/h28_varwatch_cmp.py", ["CALM70", "CALM79", "口径"]),
    ("naruto-ai/.tmp/make_eval3.py", ["EVAL_1114", "[FAIL] D", "F = 2.124"]),
    ("naruto-ai/.tmp/h18_startpos.py", ["loc", "corr"]),
    ("naruto-ai/.tmp/h18_feedback.py", ["前", "分档", "tag"]),
    ("naruto-ai/.tmp/h18_variance.py", ["漂移", "方差"]),
    ("naruto-ai/.tmp/h18_margin.py", ["bc_top", "margin"]),
    ("naruto-ai/.tmp/h18_opponent.py", ["还手", "enemy"]),
    ("naruto-ai/.tmp/h18_family_sd.py", ["sd", "tag"]),
    # 交付说明：选型结论已订正为「没有显著差别」
    ("naruto-ai/README_DELIVER_LOCAL.md",
     ["70 维和 79 维没有显著差别", "2.124", "prev_move",
      "TAKEOVER_TAGS", "方差", "val_bal",
      "混合是折中不是两全", "−0.0685", "背答案",
      "Δ = cast(A=70维) − cast(B=79维) = +2.902", "|Δ|/2σ = 1.171",
      "单元内截断", "保留率", "cov(A,B)=0.209",
      "正 = 70 维更高", "方向和离线相反", "稳定命中」这四个字仍未证明"]),

    # ===== 第二十九章：真 CD 三臂 A/B（含第一版泄漏自查）=====
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 二十九、",
      "### 29.0 三句话", "### 29.1 补数据", "### 29.2 三臂数据集",
      "### 29.3 第一版 A/B 的结论是假的", "### 29.4 订正后的协议",
      "### 29.5 订正后的结果", "### 29.6 一个值得注意的旁证",
      "### 29.7 可复用结论",
      "18580", "realcd4", "6066", "18270", "213193",
      "0.2848", "0.3102", "0.2688", "0.2417",
      "+0.1946", "0.0350", "+0.1261", "-0.0685", "0.0198", "-0.0160",
      "75.0%", "91.7%", "83.3%", "51.6%", "54.9%",
      "hold_nf ∩ hold_mix", "assert leak_n == 0",
      "0.1994~0.3261", "折中", "背过答案", "3.15 倍",
      "P1 rcd 在真CD上 > nf + 2σ", "P2 mix 在真CD上 ≥ rcd − 2σ"]),
    # 第一版（含泄漏）+ 自查脚本 + 订正版，三个都必须在包里
    ("naruto-ai/.tmp/h29_build.py",
     ["h29_rcd_files.txt", "h29mix70", "REALCD", "逐位自检"]),
    ("naruto-ai/.tmp/h29_ab.py",
     ["split_group", "eval_metrics", "N_CLS = 27", "h29_ab.json"]),
    ("naruto-ai/.tmp/h29_leakchk.py",
     ["泄漏率", "hold_nf", "hold_rcd", "split_group"]),
    ("naruto-ai/.tmp/h29_ab2.py",
     ["nested", "assert leak_n == 0", "mix_tr2", "h29_ab2.json"]),
    ("naruto-ai/.tmp/h29_rcd_files.txt",
     ["teach-1114-025640-realcd4.jsonl", "teach-1113-132949-realcd3.jsonl"]),
    # 文档生成脚本本身（`mode=%s` 才是脚本里的真实写法，不是 `mode=replace`）
    ("naruto-ai/runtime/_doc_ch29.py",
     ["## 二十九、", "mode=%s", "连续问号", "cut = doc[:pos] if nxt < 0"]),
    # ===== 第三十章：混合臂是损失权重，不是信息冲突 =====
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 三十、",
      "### 30.0 三句话", "### 30.1 为什么先怀疑",
      "### 30.2 加权训练的实现", "### 30.3 主表",
      "### 30.4 判据", "### 30.5 换个问法",
      "### 30.6 最终定位", "### 30.7 一个仍未解释的现象",
      "### 30.8 可复用结论",
      "wmix_p50", "wmix_p30", "0.2869", "0.2762", "0.2530",
      "DOMINATE", "TRADE", "TIE",
      "-0.0317", "0.0043", "-0.0233", "+0.1595", "+0.1713", "+0.1261",
      "5.4 : 1", "0.2170", "+0.0330", "0.0009", "10696", "7.6%",
      "几乎总是权重问题，不是信息冲突"]),
    ("naruto-ai/.tmp/h30_weight.py",
     ["build_pools", "sample_batch", "train_weighted", "P_RCD", "rcd_pool", "h30_weight.json"]),
    ("naruto-ai/.tmp/h30_pareto.py",
     ["DOMINATE", "TRADE", "TIE", "h30_pareto.json", "两两关系"]),
    ("naruto-ai/runtime/_doc_ch30.py",
     ["## 三十、", "mode=%s", "连续问号"]),
    # ===== 第三十一章：换逐拍判据没能救在线 A/B（H31 否证）=====
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 三十一、",
      "### 31.0 三句话", "### 31.2 主结果",
      "### 31.3 踩到的一个实现 bug",
      "### 31.4 方差到底来自哪里",
      "### 31.5 差点又读出一个假的显著差异",
      "### 31.7 可复用结论",
      "8.6245", "7.3915", "15.1858", "23.9052", "1.447", "3.234",
      "0.490", "5.017", "10.245", "5.195", "6.739",
      "−0.428", "−4.229", "3.699", "−2.935", "−6.626", "2.397",
      "42.47", "c70t1", "c79a", "c79t3", "CD_IDX"]),
    ("naruto-ai/.tmp/h31_metric_sd.py",
     ["ep_metrics", "reach_ok_rate", "CD_IDX.get(nm)", "MIN_UNIQ_POS", "h31_metric_sd.json"]),
    ("naruto-ai/.tmp/h31b_variance.py",
     ["family", "within_over_across", "h31b_variance.json", "corr_len_cast"]),
    ("naruto-ai/.tmp/h31c_confound.py",
     ["SINGLETONS", "tag_weighted", "h31c_confound.json", "S1_composition_artifact"]),
    ("naruto-ai/runtime/_doc_ch31.py",
     ["## 三十一、", "mode=%s", "连续问号"]),
    # ===== 第三十二章：同会话交替（配对设计）=====
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md",
     ["## 三十二、",
      "### 32.0 三句话",
      "### 32.2 落地", "### 32.3 踩到一个新的静默失效",
      "### 32.4 核对：交替真的生效",
      "### 32.5 需要多少对", "### 32.7 可复用结论",
      "19.384", "267.734", "13.81", "39 对", "575 局/臂",
      "14.7", "7.278", "ABAB", "AAAA"]),
    ("naruto-ai/runtime/autoplay.py",
     ["_bc_ckpt_alt", "--bc-ckpt-alt", "bc_arm", "_bc_ckpt_cur"]),
    ("naruto-ai/.tmp/h31f_patch_alt.py",
     ["_bc_ckpt_alt", "bc_arm", "--bc-ckpt-alt", "_bc_ckpt_cur"]),
    ("naruto-ai/.tmp/h31d_interleave.py",
     ["G1_no_interleave_ever", "n_tags_mixed", "h31d_interleave.json"]),
    ("naruto-ai/.tmp/h31g_paircheck.py",
     ["bc_arm", "A1 bc_arm", "cast_rate", "bc_act"]),
    ("naruto-ai/.tmp/h31h_pairsize.py",
     ["var_within", "var_between", "need_pairs", "need_per_arm", "saving_ratio"]),
    ("naruto-ai/runtime/_doc_ch32.py",
     ["## 三十二、", "mode=%s", "连续问号"]),

    # ── 第三十三章（在线 A/B 的方差从哪来：三次猜测、三次实测）──────────
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十三、",
        "33.0 三句话",
        "33.1 出发状态",
        "33.2 第一次猜测：局序漂移 → 否证",
        "33.3 32 局跑完：配对确实省方差",
        "33.4 第二次猜测：相邻局正相关 → 否证",
        "33.5 第三次：cov(A,B) 才是答案（逐位吻合）",
        "33.6 方差口径：三个不同的量，别混用",
        "33.7 最终预算",
        "33.8 结论与可复用",
        "+2.427", "2.179", "2.426", "4.358",
        "+0.015", "1.93", "-0.025", "+0.030", "+0.008",
        "9.095", "0.209", "2.1792", "2.4260", "0.0%",
        "153.54", "20.05", "133.49", "79.55", "7.37",
        "49.50", "13.20", "51.51", "208 局",
        "75.98", "17.63", "4.31 倍",
        "76 对", "18 对", "8 对",
        "var(Δ)=var_A+var_B−2cov",
        # ── 33.9（自查：限长筛选有选择偏差）──
        "### 33.9 限长筛选有选择偏差（自查抓到）",
        "差 −52", "25.0 pt", "+1.615", "10.32",
        "[FAIL] Y1", "[FAIL] Y2",
        "配对单元内截断到相同拍数",
        # ── 33.10（单元内截断：偏差来自筛掉了哪些对）──
        "### 33.10 单元内截断",
        "+2.558", "86.30", "[PASS] M1", "[PASS] M2", "[FAIL] M3",
        "2.322", "2.288", "ep4/5 −17.44", "ep14/15 −11.40",
        "要降方差用", "要无偏用",
        # ── 33.11（首份按协议跑出的在线 A/B 结论）──
        "### 33.11 第一份按协议跑出的在线 A/B 结论",
        "+2.480", "2.590", "+2.698", "50.32", "59.56",
        "差 44", "23.7 pt", "0.957", "差 4.2%", "现缺 3 对",
        "[PASS] N1", "[FAIL] N2", "[PASS] N3", "[FAIL] N4", "[PASS] N5",
        "cov(A,B)=0.209",
    ]),
    ("naruto-ai/.tmp/h32m_trunc.py", [
        "cast_of", "v0_full", "v3_truncated",
        "verdict_M1", "verdict_M2", "verdict_M3"]),

    ("naruto-ai/.tmp/h32l_selection.py", [
        "paired", "self_filtered", "symmetric",
        "verdict_Y1", "verdict_Y2", "keep_ratio_a"]),

    ("naruto-ai/.tmp/h32a_paired.py", ["analyze", "long_only", "Q2", "Q3"]),
    ("naruto-ai/.tmp/h32f_drift.py", ["corr_eporder", "drift_significant", "T1", "半场"]),
    ("naruto-ai/.tmp/h32f2_budget.py", ["var_within", "se_observed", "se_predicted", "n_per_arm_2pt", "verdict_S1"]),
    ("naruto-ai/.tmp/h32h_varsrc.py", ["alt_var_all", "hist_var_all", "ratio_long", "per_tag_var_median", "verdict_D1"]),
    ("naruto-ai/.tmp/h32i_budget2.py", ["var_total", "var_within", "var_between", "budget_total_2pt", "budget_within_2pt", "budget_long_2pt"]),
    ("naruto-ai/.tmp/h32j_lag1.py", ["lag1", "cov_AB", "se_paired_pred",
                                      "verdict_A1", "verdict_A2"]),
    ("naruto-ai/.tmp/h32k_budget3.py", ["budget", "var_d", "verdict_Z1",
                                        "two_wrong_explanations"]),
    ("naruto-ai/.tmp/h32e_patch_src.py", ["_bc_src", "bc_src", "TAKEOVER_TAGS"]),
    ("naruto-ai/.tmp/h32e_srccheck.py", ["bc_src", "mis", "bcact"]),
    ("naruto-ai/.tmp/h32g_patch_filter.py", ["file_is_takeover", "PROBE_ROWS", "bc_src", "keep"]),
    ("naruto-ai/.tmp/h32g_check.py", ["file_is_takeover", "in_taglist", "fold1"]),
    ("naruto-ai/.tmp/h32d_fold1.py", ["fold1", "TAKEOVER_TAGS", "假阳性"]),
    ("naruto-ai/.tmp/h32n_final_ab.py", ["cast_of", "full", "truncated",
                                         "verdict_N1", "verdict_N2",
                                         "verdict_N3", "verdict_N4",
                                         "verdict_N5", "keep_ratio_a"]),
    ("naruto-ai/.tmp/h33_fix2.py", ["现缺 3 对", "ast.parse"]),
    ("naruto-ai/.tmp/h33_fixbom.py", ["utf-8-sig", "BOM"]),

    # ── 第三十四章（H21 补到 36 对：显著了，但方向读反了）──
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十四、",
        "34.0 三句话",
        "34.1 H21 假设与判据",
        "34.2 现场",
        "34.3 结果",
        "34.4 但方向读反了",
        "34.5 四项指标同一批 36 对一起报",
        "34.6 验收第三条的正确状态",
        "34.7 「稳定命中」这四个字仍未证明",
        "34.8 为什么会反号",
        "34.9 可复用结论",
        "+2.902", "1.239", "2.478", "1.171", "+5.007", "88.75",
        "+2.805", "0.958", "+2.381", "13.226", "10.845",
        "+1.775", "4.797", "+0.121", "0.117", "39.699", "37.924",
        "0.746", "0.625", "+3.056", "31.000", "27.944",
        "0.3672", "0.2620", "70 维出招率更高", "离线优势在线上直接反号",
        "纯叙述 bug", "反例约定",
        # 34.10 / 34.10.1
        "### 34.10 34.8 第 3 条候选",
        "### 34.10.1 一个必须自曝的设计错误",
        "+8.484", "-11.386", "11.46 pt", "9.08 pt", "2.38 pt",
        "still → move", "恒真的废判据", "sume ≡ −cast",
        "0.3672", "0.2620",
    ]),
    ("naruto-ai/.tmp/h21_hypothesis.py", [
        "H21-1", "H21-2", "H21-3", "H21-4", "H21-5", "反例约定"]),
    ("naruto-ai/.tmp/h21_run_eval.py", [
        "pairs_of", "d_of", "H21_1", "H21_4", "merged_truncated"]),
    ("naruto-ai/.tmp/h21_hitdmg.py", ["S1_hit_better_79", "S3_must_disclaim"]),
    ("naruto-ai/.tmp/h21_signcheck.py", [
        "arm %s -> %s", "d0 = np.array", "70 维出招率更高", "h21_signcheck"]),
    ("naruto-ai/.tmp/h21_deep.py", [
        "正 = 70 维更高", "ncast", "交叉印证", "h21_deep"]),
    ("naruto-ai/.tmp/h21_fixsign.py", [
        "订正框已插入", "第三节第 3 条已改写"]),
    ("naruto-ai/.tmp/h21_zsplit.py", [
        "split3", "h21_zsplit", "Z4", "sume"]),
    ("naruto-ai/.tmp/h21_eval.py", ["EVAL_1114", "正 = 70 维更高"]),

    # ── 第三十五章（H22：反号机制锁定在斜向走位后的惯性）──
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十五、",
        "35.0 三句话",
        "35.1 H22 假设与判据",
        "35.2 训练集参考",
        "35.3 线上侧",
        "35.4 成分 vs 映射",
        "35.5 决定性切片",
        "35.6 与前面几章的关系",
        "35.7 可复用结论",
        "2.462", "46.29", "68.95", "70.19", "58.19",
        "0.2517", "0.1273", "86.02", "79.37", "0.1353",
        "12.324", "10.331", "11.524", "+1.193", "+0.800",
        "0.99", "0.19", "0.95", "14.68", "2.86", "4.64", "8.59",
        "3.95 pt", "斜向走位后的走位惯性", "差异朝哪边", "子集",
    ]),
    ("naruto-ai/.tmp/h22_hypothesis.py", [
        "P1", "P2", "P3", "P4", "P5", "反例约定", "h22_train_ref"]),
    ("naruto-ai/.tmp/h22_online_prev.py", [
        "rebuild", "tvd", "same_pct", "P4", "h22_online_prev"]),
    ("naruto-ai/.tmp/h22_cond.py", [
        "by_bucket", "重加权", "comp_effect_pt", "map_effect_pt", "h22_cond"]),
    ("naruto-ai/.tmp/h22_diag.py", [
        "四斜", "still (8)", "diag_share", "X3", "h22_diag"]),

    # ── 第三十五章 35.8 + 第三十六章（训练集基线把 35.5 的读法又推翻一次）──
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "### 35.8 一个必须立刻加的基线",
        "## 三十六、",
        "### 36.0 三句话",
        "### 36.1 三方分布",
        "### 36.2 于是 §34",
        "### 36.3 假人场为什么系统性奖励过度出招",
        "### 36.4 验收第三条的正确判据",
        "### 36.5 这一章改了什么",
        "### 36.6 可复用结论",
        "3.77", "5.07", "54693", "39480", "90236", "94.61%",
        "3.9 倍偏离", "1.30 pt", "20.25%",
        "44.10", "50.86", "5.04", "60.53", "27.14", "12.32",
        "50.47", "39.24", "10.29",
        "+16.44", "−23.72", "+7.28", "+6.37", "−11.62", "+5.25",
        "47.44", "23.24", "2.6 倍", "方向不明的指标",
        "假人场偏向过度出招", "在判据层",
        "读法在 35.8 被推翻",
    ]),
    ("naruto-ai/.tmp/h22_train_cond.py", [
        "Y1", "Y2", "Y3", "Y4", "h22_train_cond"]),
    ("naruto-ai/.tmp/h22_tri.py", [
        "U1", "U2", "U3", "devA", "h22_tri"]),
    ("naruto-ai/runtime/_doc_ch36.py", [
        "ADD358", "ADD36", "35.8", "三十六"]),
    ("naruto-ai/runtime/_dedup_ch35.py", [
        "重复后缀", "SUF1", "SUF2"]),

    # 第三十七章：受击场的 H23（--enemy-atk）
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十七、", "### 37.0 三句话", "### 37.1 H23 假设与判据",
        "### 37.2 场景确实成立", "### 37.3 主结果：局长才是硬证据",
        "### 37.4 F/H 之争：不是逃跑，是长连段",
        "### 37.5 一行 ≠ 一次按键",
        "### 37.6 于是 §36 与本章不矛盾", "### 37.7 可复用结论",
        "247", "300 拍", "5/8", "3/8", "0.215", "1.067",
        "76.1", "69.1", "3.29", "23.67", "1.40", "0.33", "9.60",
        "178 次", "换场景换的不是模型", "23.24", "100.0%",
    ]),
    ("naruto-ai/.tmp/h23_hypothesis.py", [
        "H23", "Q1", "Q2", "Q3", "Q4", "Q5", "enemy-atk"]),
    ("naruto-ai/.tmp/h23_eval.py", [
        "hp_min", "dmg_taken", "uniq", "Q1", "Q5"]),
    ("naruto-ai/.tmp/h23_combat.py", [
        "REACH", "inreach_pct", "cast_inreach", "R1", "R4"]),
    ("naruto-ai/.tmp/h23_keys.py", [
        "cn_mean", "hits_per_cast", "atk_share", "V1", "V4"]),
    ("naruto-ai/.tmp/h23_survive.py", [
        "full", "hp_o_min", "W1", "W3"]),
    ("naruto-ai/runtime/_doc_ch37.py", [
        "## 三十七、", "mode=%s", "37.7"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十八、把「79 维线上更差」拆到底",
        "38.0 三句话", "38.1 H24 判据", "38.2 B 组先被自己的实现打掉",
        "38.3 三口径对账", "38.4 局长混淆", "38.5 但受击场没有被局长混淆",
        "38.6 但「局长」这个指标本身不可复现", "38.7 「多按次数」口径重算",
        "38.8 这是第四次", "38.9 本轮需要改写的既有结论", "38.10 可复用结论",
        "+2.902", "2.478", "\u22120.217", "\u22120.478", "76.2%", "+0.48",
        "+14.56", "+13.64", "6.3%", "\u221253.0", "\u221213.2",
        "1.95 倍", "300 拍", "天花板效应", "max(1, cn)"]),
    ("naruto-ai/.tmp/h24_load.py", [
        "def load(", "def pairs_of(", "def cast(", "def stat(",
        "bc_arm", "uniq"]),
    ("naruto-ai/.tmp/h24_robust.py", [
        "三口径", "pairs_of", "C1", "C2", "C3", "corr(\u5c40\u957f, cast)"]),
    ("naruto-ai/.tmp/h24_lenconf.py", [
        "D1", "D2", "D3", "BANDS", "shrink"]),
    ("naruto-ai/.tmp/h24_endstate.py", [
        "SCENES", "hpo_kill_pct", "hps_dead_pct", "E2", "E3", "E4"]),
    ("naruto-ai/.tmp/h24_a_eval.py", [
        "A1", "A2", "A3", "A4", "A5", "A6", "per_batch", "rate_a", "rate_b"]),
    ("naruto-ai/.tmp/h24_len_metric.py", [
        "three_ways", "r1_median", "r3_paired_mean", "F1", "F2", "F3"]),
    ("naruto-ai/.tmp/h24_hurt_strat.py", [
        "BANDS", "cast_raw", "cast_strat", "G1", "G2"]),
    ("naruto-ai/.tmp/h24_keys_fix.py", [
        "surplus", "per100", "H2", "H3"]),
    ("naruto-ai/runtime/_doc_ch38.py", [
        "## 三十八、", "ANCHOR", "SELFCHECK", "mode=%s"]),
    ("naruto-ai/runtime/_readme_ch38.py", [
        "第三十八条", "ANCHOR", "BLOCK"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 三十九、受击场 24 对定稿", "39.0 三句话", "39.1 H24-A 判定", "39.2 把", "39.3 一次公式错误", "39.4 一个 falsy 陷阱", "39.5 三种剔除口径的真实含义", "39.6 本轮要改的既有结论", "39.7 正确的在线判据：打死率", "39.8 可复用结论", "−21.4", "−23.2", "−22.6", "2σ 39.2", "+13.023", "+12.721", "+0.302", "2σ 3.881", "94%", "21.5%", "2.3%", "5.4 倍", "92 对", "96.1", "+0.194", "2σ 0.175", "0.9884", "+0.81", "+0.48", "天花板效应"]),
    ("naruto-ai/.tmp/h24_cast_split.py", [
        "def parts(", "atk_pct", "skl_pct", "sup_per100", "J1", "J2", "J3"]),
    ("naruto-ai/runtime/_doc_ch39.py", [
        "## 三十九、", "ANCHOR", "SELFCHECK", "mode=%s", "39.7 正确的在线判据"]),
    ("naruto-ai/.tmp/h24_killrate.py", [
        "def cast(", "K1", "K2", "K3", "killrate", "h24_killrate"]),
    ("naruto-ai/runtime/_readme_ch39.py", [
        "第三十九条", "94%", "92 对", "自相矛盾", "−22.6", "2σ 39.2", "+0.194", "2σ 0.175"]),
    ("naruto-ai/README_DELIVER_LOCAL.md", [
        "第三十九条", "94%", "92 对", "自相矛盾", "−22.6", "2σ 39.2",
        "+0.194", "2σ 0.175"]),
    ("naruto-ai/runtime/ab_protocol.py", ["def episodes(", "def pairs_of(", "def parts(", "def killed(", "def hp_end(", "def delta_expr(", "def analyze(", "def report(", "def arm_map_from_logs(", "def attach_ckpt(", "def _read_any(", "_ARM_RE", "arm_mismatch", "len_samekill", "ceiling_pct", "McNemar", "mcnemar"]),
    ("naruto-ai/runtime/_doc_ch40.py", ["ANCHOR", "SELFCHECK", "anchor 出现"]),
    ("naruto-ai/runtime/_readme_ch40.py", ["ANCHOR", "series_end", "### 第四十条"]),
    ("naruto-ai/runtime/_fix_ch40.py", ["ANCHOR", "anchor 出现"]),
    ("naruto-ai/runtime/_fix_readme40.py", ["PREFIX", "series_end"]),
    ("naruto-ai/.tmp/h40_eval.py", ["ANCHOR", "BLOCK", "CHECKS"]),
    ("naruto-ai/.tmp/h24_fix_hpo.py", ["hpo_end", "or 1.0"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", ["## 四十一、H26", "### 41.2 分解式", "### 41.4 分辨力", "### 41.5 受击场的 44.7% 零值", "### 41.6 又一次恒真判据：S1", "### 41.8 可复用结论", "+0.06879", "+0.13791", "-0.07363", "104.8%", "158 对", "2.12", "44.7%", "缩小 -0.0%", "恒等于全量均值"]),
    ("naruto-ai/runtime/_doc_ch41.py", ["## 四十一、", "CHECKS", "cut = doc[:pos] if nxt < 0"]),
    ("naruto-ai/runtime/_readme_ch41.py", ["第四十一条", "series_end", "h26c_power.py"]),
    ("naruto-ai/.tmp/h26c_power.py", ["need_pairs", "self_consistent", "q2", "q3"]),
    ("naruto-ai/.tmp/h26d_strat.py", ["S1", "S2", "within_weighted", "shrink"]),
    ("naruto-ai/.tmp/h26_eval41.py", ["11.3 分辨力", "158 对", "44.7%"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", ["## 四十二、把验收第三条按字面判一遍", "### 42.1 H28 判据", "### 42.2 按字面判的结果", "### 42.3 顺手抓到的量纲错配", "### 42.4 受击场命中率崩塌", "### 42.7 可复用结论", "40.0%/38.0%", "2.3%/0.0%", "0.6481", "0.1440", "15.727", "41.7%", "+29.7 pt", "39.3% vs 41.0%", "2.16 m"]),
    ("naruto-ai/runtime/_doc_ch42.py", ["## 四十二、", "cut = doc[:pos] if nxt < 0", "CHECKS"]),
    ("naruto-ai/runtime/_readme_ch42.py", ["第四十二条", "series_end", "h28i_dup.py"]),
    ("naruto-ai/.tmp/h28_hitstab.py", ["N1", "N2", "N3", "N4", "p10"]),
    ("naruto-ai/.tmp/h28c_dn.py", ["DIST_NORM", "TVD", "h28c"]),
    ("naruto-ai/.tmp/h28f_hitwhy.py", ["T1", "T4", "hp_const"]),
    ("naruto-ai/.tmp/h28h_oppobj.py", ["F1", "F3", "n_opp_uniq"]),
    ("naruto-ai/.tmp/h28i_dup.py", ["G1", "G2", "dup_pct"]),
    ("naruto-ai/.tmp/h28_eval42.py", ["12.3 量纲错配订正", "0.1440", "h28i_dup.py"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 四十三、", "### 43.1", "### 43.2", "### 43.3", "### 43.4",
        "### 43.5", "### 43.6", "### 43.7", "### 43.8", "### 43.9",
        "0.106412", "0.042290", "27.872", "2.738", "10.2 倍", "18/18 = 100%",
        "0x7c58f6566b00", "0x7c58f6a5a840", "dmg_true", "+0.1683", "+13.0225",
        "hp_sanity.py", "h29_swapped.py", "h29_scene_swap.py",
        "h29_hpfix_recompute.py", "dmg_taken"]),
    ("naruto-ai/runtime/hp_sanity.py", ["def verify(", "do_swap", "_approach", "HIT_MIN"]),
    ("naruto-ai/runtime/human_record.py", ["getevent", "class Recorder", "with_orbs=False", "ABS_MT_POSITION_X"]),
    ("naruto-ai/runtime/_doc_ch43.py", [
        "ANCHOR", "cut = doc[:pos] if nxt < 0", "CHECKS", "mode=%s"]),
    ("naruto-ai/runtime/_readme_ch43.py", [
        "HEAD", "def series_end(", "checks =", "mode=%s"]),
    ("naruto-ai/.tmp/h29_eval43.py", [
        "ANCHOR", "cut = doc[:pos] if nxt < 0", "checks =", "mode=%s"]),
    ("naruto-ai/.tmp/h29_hit_test.py", [
        "def snap(", "with_orbs=False", 'act.send("act1 9")', '"d_opp": d_o']),
    ("naruto-ai/.tmp/h29_reprobe.py", [
        "def run(", "def main(", '"P1_two_tables"', '"P3_opp_reads_damage"']),
    ("naruto-ai/.tmp/h29_swapped.py", [
        "def load(", "def drop_of(", '"hp_s_drop": d_s', '"C1": bool(c1)']),
    ("naruto-ai/.tmp/h29_hpfix_recompute.py", [
        "def pairs_of(", '"dmg_true": lambda e:', '"kill_true"', '"sum_dmg_true": tt']),
    ("naruto-ai/.tmp/h29_scene_swap.py", [
        "def endv(", "scenes =", 'load("teach-*-alt*.jsonl")', 'endv(e["rows"], "hp_s")']),
    ("naruto-ai/.tmp/h29_patch_hpsanity.py", [
        "OLD =", "NEW =", "_HPS.verify(env._act, do_swap=True, n=2)", "ast.parse(out)"]),
    ("naruto-ai/README_DELIVER_LOCAL.md", ["第四十三条", "0.106412", "27.872", "hp_sanity.py"]),
    ("naruto-ai/docs/BC_SCORE_FORENSICS.md", [
        "## 四十四、", "44.1", "44.4", "44.5", "44.6", "44.7",
        "44.8", "44.9", "44.11", "44.12", "第 12 个静默失效",
        "0x7c596d11b6e0", "0x7c596409ab60", "RLock",
        "## 四十五、", "45.1", "45.4", "45.5", "45.7", "45.8",
        "45.9", "45.10", "第 13 个静默失效",
        "COOLDOWN_INF", "ULT_NAMES", "GATE_BANDS", "GATE_COMBO_N",
        "combo_cast", "combo_walk", "0.1045", "0.0572", "1.83",
        "每命中伤害"]),
    ("naruto-ai/runtime/touch_stick.py", [
        "470", "1300", "320", "DOWN_OVERRIDE", "_clamp", "1438",
        "motionevent", "DIFF_MOVED", "def push(", "def pull_away("]),
    ("naruto-ai/runtime/adb_act.py", [
        "class AdbActClient", "RLock", "BTN_POS", "TAP_MS",
        "def frame_diff_of(", "def _do_index(", "SERIAL"]),
    ("naruto-ai/runtime/nrtnet.py", [
        "LD_ACT", "AdbActClient", "adb 后端"]),
    ("naruto-ai/runtime/autoplay.py", [
        "SKILL_GATE", "GATE_WANT", "GATE_BANDS", "GATE_COMBO_N",
        "ULT_NAMES", "_skill_allowed", "SKILL_PULL",
        "combo_cast", "combo_walk", "--skill-gate", "--atk-cd"]),
    ("naruto-ai/runtime/_doc_ch45.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "MUST", "自检"]),
    ("naruto-ai/runtime/_ch45.md", [
        "45.1", "45.10", "S1", "E1", "O1", "0.1045"]),
    ("naruto-ai/runtime/_ch46.md", [
        "46.1", "46.5", "46.6", "46.8", "H32-2", "0.3353",
        "第 14 个静默失效", "第 15 个静默失效"]),
    ("naruto-ai/runtime/_ch46b.md", [
        "46.9", "46.10", "0.1042", "0.0138", "分布外坍缩"]),
    ("naruto-ai/runtime/_doc_ch46.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "MUST"]),
    ("naruto-ai/runtime/_doc_ch46b.py", [
        "ANCHOR", "cut = doc[:pos + 1] if nxt < 0", "插入 46.9/46.10"]),
    ("naruto-ai/.tmp/h45_patch_closeswing.py", [
        "BAND_ATK_TOL", "SKILL_GATE", "_NEAR_EXIT"]),
    ("naruto-ai/.tmp/h45_patch_combostill.py", [
        "combo_cast", "SKILL_GATE", "pick_skill"]),
    ("naruto-ai/.tmp/h45_audit_probe.py", [
        "replay", "real_avail", "now恒0"]),
    ("naruto-ai/.tmp/h46_ab.py", [
        "paired", "per_hit", "bc_arm"]),
    ("naruto-ai/.tmp/h45_build_eval.py", [
        "pooled", "arm_incr", "<CLOUD_WORKSPACE>"]),
    ("naruto-ai/.tmp/h32_patch_gatebands2.py", [
        "bands", "GATE_BANDS", "skill_gate"]),
    ("naruto-ai/.tmp/probe_lockmove.py", [
        "combo_lock", "_cb4.py", "GATE_COMBO_N"]),
    ("naruto-ai/.tmp/probe_atkavail.py", [
        "attack", "last_atk"]),
    ("naruto-ai/.tmp/h32_unified.py", [
        "PASS", "backend"]),
]

def main(zp):
    z = zipfile.ZipFile(zp)
    names = set(z.namelist())
    bad = 0
    for path, pats in CHECKS:
        if path not in names:
            print("MISS %s" % path)
            bad += 1
            continue
        try:
            text = z.read(path).decode("utf-8", "replace")
        except Exception as e:
            print("ERR  %s  %s" % (path, e))
            bad += 1
            continue
        miss = [p for p in pats if p not in text]
        if miss:
            print("FAIL %s -> %s" % (path, miss))
            bad += 1
        else:
            print("OK   %s -> %d 项" % (path, len(pats)))
    print("[zip] %s  %d files  bad=%d" % (zp, len(names), bad))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
