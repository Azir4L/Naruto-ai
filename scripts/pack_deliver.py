"""把项目打包成可交付给别人的 zip。

设计原则
--------
1. **只打「别人能跑起来」的最小闭环**，不打 15 GB 的原始抓包。
2. 抓包给出**可选的样本**（1 个文件的头 N 行），让别人能看懂格式、能自己跑通
   建集 → 训练 → 评估，但不会拿到几百 MB 的私有数据。
3. 二进制（`dist/bin/*`，14 个设备侧工具 × 2 架构）全打 —— 这些是产物，
   没源码别人也能直接 push 到设备上跑。
4. `models/` 只打**配置/表类**的 json（< 1 MB），不打 `opp_walk.npz`（3 GB）
   这类中间 dump。
5. 附一份 `README_DELIVER.md`，写清「这是什么、怎么跑、有哪些坑」。

用法
----
    py -u scripts/pack_deliver.py                 # 默认输出到 dist/naruto-ai-deliver-<日期>.zip
    py -u scripts/pack_deliver.py --out xxx.zip
    py -u scripts/pack_deliver.py --with-data 3   # 每个采集文件带前 3 万行
"""
import argparse
import json
import os
import sys
import time
import zipfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SKIP_DIRS = {"__pycache__", ".git", ".idea", ".vscode"}


def _walk(base, exts=None, max_mb=None, skip_names=None):
    """递归列出文件（相对 ROOT 的路径）。"""
    out = []
    skip_names = skip_names or set()
    b = os.path.join(ROOT, base)
    if not os.path.isdir(b):
        return out
    for dirpath, dirnames, filenames in os.walk(b):
        dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
        for fn in filenames:
            if fn in skip_names:
                continue
            if exts and not any(fn.lower().endswith(e) for e in exts):
                continue
            full = os.path.join(dirpath, fn)
            rel = os.path.relpath(full, ROOT).replace("\\", "/")
            try:
                sz = os.path.getsize(full)
            except OSError:
                continue
            if max_mb is not None and sz > max_mb * 1024 * 1024:
                continue
            out.append((rel, full, sz))
    return out


# ── 各个「包内目录」要装什么 ──────────────────────────────────────
def collect(max_data_lines=0):
    """返回 [(包内路径, 本地绝对路径 或 None, 大小)]，None 表示要现场生成。"""
    items = []

    # 1) 代码：runtime / train / prog / device / scripts / tools 的 .py .c .sh .md
    code_exts = (".py", ".c", ".h", ".sh", ".md", ".json", ".txt")
    for d in ("runtime", "train", "prog", "device", "scripts"):
        for rel, full, sz in _walk(d, exts=code_exts, max_mb=2):
            items.append((rel, full, sz))
    # tools 只打 .py（它的 ckpt 是别人的模型，10 MB×5 不打）
    for rel, full, sz in _walk("tools", exts=(".py",), max_mb=2):
        items.append((rel, full, sz))

    # 2) 文档
    for rel, full, sz in _walk("docs", exts=(".md",), max_mb=4):
        items.append((rel, full, sz))
    for fn in ("HANDOFF_1111.md", "HANDOFF_1112.md", "HANDOFF_1112B.md",
               # ★ 交付说明（2026-11-14）：必须跟着包走。
               #   原因：docs 第二十三章之后的离线结论全部指向「79 维更好」，
               #   而线上实测 79 维是被 prev_move 正反馈自锁拖垮的负收益版本
               #   （出招 −43.67 次/组、伤害 −0.353）。只读离线数字的人
               #   一定会选错 ckpt，所以这一页要放在包根目录，不能只留在 docs 里。
               "README_DELIVER_LOCAL.md"):
        p = os.path.join(ROOT, fn)
        if os.path.isfile(p):
            items.append((fn, p, os.path.getsize(p)))

    # 3) 设备侧二进制（产物，直接能 push 到设备跑）
    for rel, full, sz in _walk("dist/bin", max_mb=8):
        items.append((rel, full, sz))

    # 4) models 里的「表/配置」（< 1 MB 的 json），排除大 dump
    for rel, full, sz in _walk("models", exts=(".json",), max_mb=1):
        items.append((rel, full, sz))

    # 5) ckpt：只要生产权重与评估结果，不要中间扫描
    #    ★ 2026-11-12：`_v14f_s0.pt.fold.json` / `_v14b_s0.pt` 是第十六章
    #    「折叠落地 + 同数据对照」的两个生产权重，缺了接手的人就没法复现
    #    16.18 那组 A/B（fold 离线显著但接管不转化）。
    keep_ckpt = {"_v9h_s0.pt", "_v7_s0.pt", "bc_file_obs34.pt", "hit_auc.json",
                 "_cv_pool.json", "_cv_pool_s1.json", "_cv_pool_s2.json",
                 "_cv_pool_s3.json", "_cv_pool_s4.json", "_cv_time.json",
                 "_cv_incr.json", "_bc_actor_selfcheck.json", "policy_cmp.json",
                 "_v13_s0.pt", "_v13h_s0.pt", "_v14b_s0.pt", "_v14f_s0.pt",
                 "_v14f_s0.pt.fold.json",
                 # ★ 2026-11-12 深夜（第十八章）：受击标签的受控 A/B 一对权重，
                 #   必须成对交付——只给改标版会让接手的人无法复现「Δ 在噪声内」。
                 "_v15nf_s0.pt", "_v15hs_s0.pt", "_v15full_s0.pt",
                 # ★ 2026-11-13（第十九章）：self_state v2 的配对权重，
                 #   必须成对交付——v16nf/v16ss 只差 idx38 一列，
                 #   缺一个就复现不出 19.13 那组「受击期出手率 4 轮同向」。
                 "_v16nf_s0.pt", "_v16ss_s0.pt"}
    for rel, full, sz in _walk("ckpt", max_mb=4):
        if os.path.basename(full) in keep_ckpt:
            items.append((rel, full, sz))

    # 6) .tmp 里的分析脚本（只挑能复现本轮结论的那几个，不带数据）
    #    ★ 2026-11-12：第十六章所有配对 A/B 都靠这几个脚本，
    #    只交结论不交脚本，接手的人无法验证 mean±σ/2σ 是怎么算出来的。
    keep_tmp = {
    "h29_patch_chk.py",
    "h29_patch_chk2.py",

    "h29_hpconst_split.py",
    "h29_hpconst_why.py",
    "h29_live_probe.py",
    "h29_hit_test.py",
    "h29_reprobe.py",
    "h29_swapped.py",
    "h29_hpfix_recompute.py",
    "h29_scene_swap.py",
    "h29_patch_hpsanity.py",
    "h29_eval43.py",
    "h29_hpconst_split.json",
    "h29_hpconst_why.json",
    "h29_live_snapshot.json",
    "h29_hit_test.json",
    "h29_reprobe.json",
    "h29_swapped.json",
    "h29_hpfix_recompute.json",
    "h29_scene_swap.json",
    "h43_patch.py",

    "h28_hitstab.py",
    "h28b_dist.py",
    "h28c_dn.py",
    "h28d_hitcollapse.py",
    "h28e_hitgrid.py",
    "h28f_hitwhy.py",
    "h28g_hpconst.py",
    "h28h_oppobj.py",
    "h28i_dup.py",
    "h28_eval42.py",
    "h28_hitstab.json",
    "h28b_dist.json",
    "h28c_distdenorm.json",
    "h28d_hitcollapse.json",
    "h28e_hitgrid.json",
    "h28f_hitwhy.json",
    "h28g_hpconst.json",
    "h28h_oppobj.json",
    "h28i_dup.json",

    "h26_hypothesis.txt",
    "h26_eval.py",
    "h26b_second.py",
    "h26c_power.py",
    "h26d_strat.py",
    "h26_eval41.py",
    "h26_first.json",
    "h26_second.json",
    "h26_third.json",
    "h26_fourth.json",

                # 第四十六章：闸门数据三把尺子 + 近身空转（见 docs §46）
                "h45_build_eval.py",
                "h45_why_nosub.py",
                "h45_audit_probe.py",
                "h45_patch_closeswing.py",
                "h45_patch_combostill.py",
                "h46_ab.py",
    "h47_cn.py",
    "h47_geo.py",
    "h47_band.py",
    "h47_gap.py",
    "h47_seq.py",
    "h47_perpress.py",
    "h47_press2.py",
    "h47_fix_wall.py",
    "h48_cmp.py",
    "h48_ep.py",
    "h48_why.py",
    "h48_final.py",
    "h48_wall.py",
    "h48_patch_holdatk.py",
    "h48_patch_holdgap2.py",
    "h48_revert_holdgap.py",

                # 第四十四/四十五章：走位通道破案 + 技能闸门（见 docs §44 §45）
                "h32_patch_skillgate.py",
                "h32_wire_skillgate.py",
                "h32_patch_gateband.py",
                "h32_patch_ultfix.py",
                "h32_patch_atkprimary2.py",
                "h32_patch_combocast.py",
                "h32_patch_combowalk.py",
                "h32_patch_gatebands2.py",
                "probe_atkavail.py",
                "probe_cross.py",
                "probe_picknone.py",
                "probe_lockmove.py",
                "probe_cdtrace.py",
                "probe_ult3.py",
                "probe_clock.py",
                "audit_adb2.py",
                "h32_unified.py",
                "h32_e2e.py",
                "h32_owner2.py",

                # 第三十七章：受击场（--enemy-atk）里 79 维更好，见 docs §37
                "h23_hypothesis.py", "h23_eval.py", "h23_combat.py",
                "h23_keys.py", "h23_survive.py",
                # 第三十八章：cast 的分母是局长（三口径对账 + 分层）
                "h24_load.py", "h24_robust.py", "h24_lenconf.py", "h24_endstate.py", "h24_a_eval.py", "h24_len_metric.py", "h24_hurt_strat.py", "h24_keys_fix.py", "h24_keys.py", "h24_scene.py", "h24_recon.py", "h24_patch_chk.py",
                # 第三十九章：cast 拆 attack/skill + falsy 陷阱 + 打死率
                "h24_killrate.py", "h24_fix_hpo.py", "h24_zero.py", "h24_zero2.py", "h24_zero3.py", "h24_zero4.py", "h24_patch_chk39b.py", "h24_patch_chk39c.py", "h24_eval39.py",
    "ab_protocol.py",
    "h40_eval.py",
    "h40_patch_chk.py",
                # 第三十九章：cast 拆 attack/skill（§38.7 撤回）
                "h24_cast_split.py", "h24_patch_chk39.py", "h24_eval.py",
                "cv_pool.py", "cv_time.py", "cv_incr.py", "cv_time2.py",
                "h6b_ceiling.py", "pool_summary.py",
                "take_check.py", "take_lag.py", "take_lag2.py",
                "take_diag.py", "take_dist.py",
                # ★ 2026-11-12 深夜（第十七/十八章）：静默失效自查、受击 A/B、配对统计。
                #   第十八章 18.5 的 Δ/2se 判定就是 ab_hs.py + h9n_stats.py 算出来的，
                #   不带这两个脚本，结论就只能是「相信我」。
                "ab_hs.py", "h9n_stats.py", "h9l_offline_hitstun.py",
                "h9m_online_detail.py", "_cnt_hs.py", "v15_check.py",
                "h9d_hitstun.py", "h9k_why_age.py", "h9g_airborne.py",
                "h9h_air_proxy.py", "h9i_move_lag.py", "h9c_under_attack.py",
                # ★ 2026-11-13（第十九章）：self_state v2 的配对 A/B 与六个条件率。
                #   19.13 的「每拍伤害是乘积型总指标、看不见等价取法」这条结论
                #   全靠 cond_metrics.py 把密度与单发拆开才成立。
                "cond_metrics.py", "ab_ss2.py", "probe_hp_loose.py",
                # ★ 2026-11-13（19.17）：离线逐桶对照，19.17 那张「down 档 L1 135.1→5.6」
                #   的表就是它跑出来的；不带它就没法复核「v2 是条件规则不是保守化」。
                "h19_offline_ss2.py",
                # ★ 2026-11-13（第二十章）：无尽火力 vs 真 CD 的四个实测脚本。
                #   20.4 的「就绪 9.34 个/拍」、20.7 的「4.48 vs 9.3~9.8」、
                #   20.8 的「1.462 vs 0.421 bit」、20.9 的校准表，
                #   分别是 _chk_orbs.py / rdy_scan.py / cd_mi.py / cd_calib.py 跑出来的。
                #   20.11（修正版）的掩码矩阵与误差分解是 prog/mask_matrix.py、
                #   prog/mask4.py、prog/ult_gap.py、prog/cd_maptest.py 跑出来的
                #   （prog/ 整目录已打包，这里只补 .tmp 里的临时分析器）。
                #   ★ 原注释写的「20.11 的 CD 未就绪 80.6% vs 20.2%」那组数字已作废：
                #   它们来自 train/_chk_cd_reliance.py 里一张错位一位的手写 CDMAP。
                "cd_pair_audit.py", "cd_calib.py", "cd_mi.py", "rdy_scan.py",
                "orbs_after_fix.py",
                # ★ 2026-11-13 修正版 20.11：orbs 响应分档（20.11.5 那张表）
                "_orbresp.py",
                # ★ 2026-11-13（第二十一章）：`self_state` 标签泄漏。
                #   21.4 的 r=+0.716 / hold_cast 13.1% vs 2.9% 是 h10_ood.py + _lineage.py；
                #   21.6 的 h²+76h+28 → 85020 反解与两组同超参训练是 h10_ab_run.py；
                #   21.7 的三 seed 配对表是 h10_ab_eval.py + h10_final.py；
                #   21.8 否定「错开一拍就够」这条是 h10_shift.py；
                #   数据前提 bc_atk_v18nf_nl.npz / v19rcd2_nl.npz 由 h10_mknl.py 生成
                #   （它在 .tmp/ 里，prog/ 打包带不走）。
                "h10_mknl.py", "h10_ab_run.py", "h10_ab_eval.py",
                "h10_shift.py", "h10_final.py",
                "h10_ood.py", "_lineage.py", "h10_cf.py", "h10_v38b.py",
                # ★ 2026-11-13（第二十二章）：H11 两全解 + move 的真身。
                #   22.1 的 --files 复现性是 build_bc_atk.py（train/ 全量带走）+ 两份清单；
                #   22.3 的三臂 × 3 seed 主表是 h11_run.py；
                #   22.4 的 per-class 塌陷表是 h11_perclass.py；
                #   22.6 换尺子的两个视图是 h11_cv.py，3 seed 历史口径配对是 h12_atk_cv.py
                #   （后者把动作重映射到 0..16 修掉 h11_cv 的 10 个空输出头）；
                #   22.5 的 move 粘性三段证据是 h11_movegeom.py / h11_movegeom2.py /
                #   h11_sticky.py；两条否证是 h12_fold3.py（重标定 TVD）与 h11_lag.py；
                #   反事实「网络不读 gap 维」是 h12_gapcf.py；
                #   prev_act 整块 dropout（下一轮候选）是 h12_drop.py。
                "h11_run.py", "h11_perclass.py", "h11_cv.py", "h12_atk_cv.py",
                "h11_movegeom.py", "h11_movegeom2.py", "h11_sticky.py",
                "h11_lag.py", "h12_fold3.py", "h12_gapcf.py", "h12_drop.py",
                # ★ 2026-11-13 傍晚（第二十二章重写）：prev_act bug 的发现与修复证据，
                #   以及 H12 --hist-move 的配对 A/B。
                #   22.5 的三条独立证据 → h13_movefix.py（修复后 prev_act∈0..7 = 0 帧、
                #     gap 中位 1→14、混合预测器 0.550→0.202）；
                #   22.6.1 的状态转移分解 → h12_movehist.py / h12_movehist2.py；
                #   22.7.2 的配对 A/B → h12_ab.py；22.7.3 的留出集 per-class → h12_valpc.py。
                "h13_movefix.py", "h12_movehist.py", "h12_movehist2.py",
                "h12_ab.py", "h12_valpc.py", "h12_atkc1c2.py",
                "v18nf_files.txt", "realcd_files.txt",
                # ★ 2026-11-13 深夜（第二十三章）：--hist-move 上线 + 三个口径 bug。
                #   23.4 的干净配对 A/B（c79−c70 六项显著）→ h13_ab.py；
                #   23.2 的跨文件 prev_move 泄漏定位 → h13_mvdiag.py；
                #   23.3 的 nl70fix 只差第 38 列 → h13_xfile.py / h13_c38.py；
                #   23.6 的历史口径四臂 → h13_atk_cv.py；
                #   23.7 的同一切分三臂收口 → h13_atkval.py；
                #   23.8 的 2×2 拆解 → h13d_51.py；
                #   23.9 的换列反事实 → h13e_col38.py / h13f_c38ab.py；
                #   23.10 的四轮反事实 → h13h_leakdelta.py / h13j_c38const.py /
                #     h13k_c38what.py；
                #   23.11 的 AUC 排序（这条推翻了上一版结论）→ h13l_leakmetric.py，
                #     泄漏代价三臂 → h13m_leakcost.py；
                #   23.12 的选择泄漏膨胀 → h13n_selleak.py，预算复现 → h13o_repro.py；
                #   全量数据集体检 → h13g_leakaudit.py / h13_audit_ds.py / h13_wirechk.py。
                "h13_ab.py", "h13_mvdiag.py", "h13_xfile.py", "h13_c38.py",
                "h13_atk_cv.py", "h13_atkval.py", "h13d_51.py",
                "h13e_col38.py", "h13f_c38ab.py", "h13h_leakdelta.py",
                "h13j_c38const.py", "h13k_c38what.py",
                "h13l_leakmetric.py", "h13m_leakcost.py",
                "h13n_selleak.py", "h13o_repro.py",
                "h13g_leakaudit.py", "h13_audit_ds.py", "h13_wirechk.py",
                # ★ 第二十四章（79 维上线时撞到的两个静默失效）：
                #   24.3 的 4 批配对统计 → h14_ab4.py（单批版本 h14_ab.py）；
                #   每批的逐局体检（self 唯一值 / col38 分布 / stick_reset）→ h14_audit.py；
                #   `--ss2-busy` CLI 的落地补丁 → h14_patch_ss2.py；
                #   24.3 的数字回填 → h14_doc243.py。
                "h14_ab.py", "h14_ab4.py", "h14_audit.py",
                "h14_patch_ss2.py", "h14_doc243.py",
                # ★ 第二十五章（时间留出第一次成立 + 泄漏跨时间仍值分）：
                #   25.8 的 TAKEOVER_TAGS 补登记审计 → h15_takeover_audit.py
                #     （用日志指纹而不是文件名；31 个「漏登记」全是精确相等 vs 子串的假警报）；
                #   25.3 的时间切分 → h15_split_files.py + 三份清单 txt；
                #   25.4 的四臂数据集与嵌套自检 → h15_build.py；
                #   25.5 的四臂 × 3 seed 主表与全部配对 Δ → h15_time.py；
                #   25.6 的验收判据（判据写在训练启动之前）→ h15_verdict.py；
                #   25.7 的两个补算（泄漏值多少分 / 干净 79 维能否反超带泄漏口径）
                #     → h15_extra.py。
                "h15_takeover_audit.py", "h15_split_files.py", "h15_build.py",
                "h15_time.py", "h15_verdict.py", "h15_extra.py", "h15_diag.py",
                "h15_past_files.txt", "h15_future_files.txt",
                "h15_future2_files.txt",
                # ★ 第二十六章（prev_move 正反馈自锁 —— 离线涨 0.10、线上负收益）：
                #   26.3 的 6 组 × 3 局逐局明细与配对 Δ → h16_detail.py
                #     （main 表在 h16_ab.py；h16_detail 拆到「为什么死」这一层）；
                #   26.4 的正反馈判据 L1~L4（run_mean / run_max / 长段后出招率）
                #     → h16_loop.py；
                #   26.2 的空放率检查 → h16_reach.py；
                #   三张表健康检查（判据不是 pid，是 ok 标志）→ h16_health.py。
                "h16_ab.py", "h16_detail.py", "h16_loop.py",
                "h16_reach.py", "h16_health.py", "h16b_ab.py",
                # ★ 第二十七章（种子方差推翻第二十六章的架构级结论）：
                #   27.2 的同配方 3 seed 线上方差 → h17b_seeds.py；
                #   27.4 的逐拍判据（cast_rate / quality / reach_ok）→ h18_metric.py
                #     （CD 索引从 obs_contract 反查，不手写第二张表）；
                #   27.4b 的家族级比较（F1 五项全不显著）→ h18b_family.py；
                #   27.6 的三判据汇总 → h17_final.py；
                #   27.1 的两阶段训练（P1/P3 判据）→ h17_stage1.py / h17_online.py。
                "h17b_seeds.py", "h18_metric.py", "h18b_family.py",
                "h17_final.py", "h17_stage1.py", "h17_online.py",
                # ★ 第二十八章（五个假设否证 → 方差成立 → 机制猜测也否证）：
                #   28.1 前五个假设的载体 → h18_startpos.py（起始站位）、
                #     h18_feedback.py（前 k 拍起势）、h18_variance.py（局结构/漂移）、
                #     h18_margin.py（决策裕度）、h18_opponent.py（对手还手压力）；
                #   28.3 的 F 检验（按 tag 去均值取残差）→ h18_sd_test.py；
                #     这是本章唯一成立的那条判据的**唯一载体**；
                #   28.2 的族内 sd → h18_family_sd.py；
                #   28.9 的单步翻转率 → h28_flip.py（E 对照 0.00% 证明管线正确）；
                #   28.9 的闭环迭代 → h28_loop.py（chain_prev 自复现 100%）。
                "h18_startpos.py", "h18_feedback.py", "h18_variance.py",
                "h18_margin.py", "h18_opponent.py", "h18_sd_test.py",
                "h18_family_sd.py", "h28_flip.py", "h28_loop.py",
                # ★ 28.13：把方差栏做成常驻工具（而不是一句写在文档里的话）。
                #   h28_varwatch.py 是工具本体（前缀匹配 tag + 剔除坐标冻结废局）；
                #   h28_varwatch_cmp.py 复刻两种口径对账用的，正是它发现
                #   「F 从 2.124 虚增到 9.047」源于两个 bug；
                #   make_eval3.py 生成本轮的可复现评测报告 .cap/EVAL_1114.md。
                "h28_varwatch.py", "h28_varwatch_cmp.py", "make_eval3.py",
                # ★ 2026-11-14（第二十九章）：真 CD 三臂 A/B + 一次必须自己抓的泄漏。
                #   29.3 那张「第一版是假的」表由 h29_ab.py 跑出；
                #   把它打掉的是 h29_leakchk.py（实测泄漏率 75.0%/75.0%/83.3%）；
                #   29.5 的订正结果由 h29_ab2.py 跑出（嵌套切分 + assert leak==0）；
                #   三个数据集由 h29_build.py 建（清单 h29_rcd_files.txt 是证据本身，
                #   7 个文件名必须随包走，否则 --files 又变成空壳 API）；
                #   文档本身由 runtime/_doc_ch29.py 并入（幂等 replace）。
                "h29_build.py", "h29_ab.py", "h29_leakchk.py", "h29_ab2.py",
                "h29_rcd_files.txt", "h29_mix_files.txt",
                #   h29_eval.py 把 §29 补进 .cap/EVAL_1114.md（幂等 replace，
                #   不改造 make_eval3.py 是为了让报告保留「当时写了什么」）。
                "h29_eval.py",
                # ★ 2026-11-14（第三十章）：混合臂是损失权重不是信息冲突。
                #   30.3 的过采样主表由 h30_weight.py 跑出（p30/p50 两档 + 三臂复用 h29_ab2 的 rows）；
                #   30.5 的三态判据（DOMINATE/TRADE/TIE）与 30.6 的汇率由 h30_pareto.py 算出。
                "h30_weight.py", "h30_pareto.py",
                # ★ 2026-11-14（第三十一章）：换逐拍判据没能救在线 A/B。
                #   31.2 的 sd 对比表由 h31_metric_sd.py；31.4 的三候选方差分解由 h31b_variance.py；
                #   31.5 那个“显葰 −4.229”是怎么被打掉的由 h31c_confound.py。
                "h31_metric_sd.py", "h31b_variance.py", "h31c_confound.py",
                # ★ 2026-11-14（第三十二章）：把「配对不成立」修掉。
                #   h31d_interleave.py 证明从来没有过同会话交替；
                #   h31f_patch_alt.py 是那八处改动的记录（可重新应用）；
                #   h31g_paircheck.py 验 ABAB；h31h_pairsize.py 算出利用 14.7 倍。
                "h31d_interleave.py", "h31f_patch_alt.py", "h31g_paircheck.py",
                "h31h_pairsize.py", "h32a_paired.py", "h32f_drift.py", "h32f2_budget.py",
             "h32h_varsrc.py", "h32i_budget2.py",
             # 第三十二章 e/g：bc_src 列 + 内容判据接管过滤（取代 tag 名单）
             "h32e_patch_src.py", "h32e_srccheck.py",
             "h32g_patch_filter.py", "h32g_check.py",
             "h32g_fix.py", "h32g_fix2.py",
             # 第三十二章 b/c/d：指纹识别接管 + fold1 假阳性诊断
             "h32b_fingerprint.py", "h32c_missdiag.py", "h32d_fold1.py", "h32j_lag1.py", "h32k_budget3.py", "h32l_selection.py", "h32m_trunc.py",
             # 第三十三章 33.11：首份按协议跑出的在线 A/B 结论（h32n_final_ab.py 是载体）
             "h32n_final_ab.py", "h33_fix2.py", "h33_fixbom.py",
             # 第三十四章 H21：补 6 对 → 显著，但方向读反（h21_signcheck 是订正载体）
             "h21_hypothesis.py", "h21_run_eval.py", "h21_hitdmg.py",
             "h21_signcheck.py", "h21_deep.py", "h21_fixsign.py",
             "h21_patch_chk.py", "h21_fixchk2.py",
             # 第三十四章 34.10：动作三分（still/move/cast）+ Z3 恒真废判据的自曝
             "h21_zsplit.py", "h21_eval.py", "h21_patch2.py",
             # 第三十五章 H22：反号机制锁定在「斜向走位后的走位惯性」
             #   h22_hypothesis.py 写判据 → h22_online_prev.py 线上分布（P4 否证原假设）
             #   → h22_cond.py 成分/映射分解 → h22_diag.py 三组切片（0.99/0.19/0.95）
             "h22_hypothesis.py", "h22_online_prev.py", "h22_cond.py",
             "h22_diag.py", "h22_patch_chk.py",
             # 第三十五章 35.8 + 第三十六章：训练集基线把 35.5 的读法又推翻一次
             #   h22_train_cond.py —— 专家在四斜档 P(cast)=3.77%，79 维 2.86% 忠实
             #   h22_tri.py       —— 三方 (still, move, cast) 与 L1 距离 47.44 vs 23.24
             "h22_train_cond.py", "h22_tri.py", "h22_patch_chk2.py"}
    # ★ 20.11.7 的载体在 prog/ 下（不是 .tmp/），由下面的 prog 全量收集带走：
    #   prog/cd_takeover_check.py —— 按接管/专家拆 「gap==1 且 CD 位=0」的行，
    #   证明 A 表的 8.7%~40.6% 全来自接管批次、专家组 7 份数据全是 0.0%。
    # ★ 第二十二章：`exts` 里加了 `.txt` —— `.tmp/v18nf_files.txt` 与
    #   `realcd_files.txt` 是 22.1 复现性的**证据本身**（110 个文件名 / 3 个文件名），
    #   不带它们，`--files` 参数就只是一个空壳 API。
    for rel, full, sz in _walk(".tmp", exts=(".py", ".txt"), max_mb=1):
        if os.path.basename(full) in keep_tmp:
            items.append((rel, full, sz))

    # 6) data：只要 BC 数据集（几百 KB 级），npz 全打但限 5 MB
    for rel, full, sz in _walk("data", exts=(".npz",), max_mb=5):
        items.append((rel, full, sz))

    # 7) 采集样本（默认不带；带了就是截断版，够跑通链路）
    if max_data_lines > 0:
        cap = os.path.join(ROOT, ".cap")
        picks = ["teach-1112-164427-h5b.jsonl", "teach-1112-163214-h5a.jsonl",
                 "teach-1112-155850-h4c.jsonl"]
        for fn in picks:
            p = os.path.join(cap, fn)
            if os.path.isfile(p):
                items.append(("samples/" + fn, p, os.path.getsize(p)))

    return items


README = """# 火影 AI 训练工程 —— 交付包

这是一套「从安卓模拟器里把游戏状态读出来 → 采集专家示教 → 训练行为克隆模型
→ 在线评估」的完整流水线。目标不是赢，是**让模型学会在训练场里像人一样挑招**。

一句话现状：**在分组留出的 5 折交叉验证上，平衡准确率已经到 0.53~0.61
（验收线 0.52），但换成跨天的时间留出只有 0.33 —— 也就是说模型学到的东西
有一半是「这批数据的记忆」，不是通用策略。** 详见 `docs/BC_SCORE_FORENSICS.md`。

---

## 一、这个包能跑什么

| 你有的 | 能做的 |
|---|---|
| 只是这个包 | 读文档、看数据集统计、跑离线训练与评估（`data/*.npz` 都带了） |
| + 一台装了雷电模拟器和游戏 | 从零定位内存、起采集、看监控面板（`monitor.py`） |
| + 设备侧二进制 | `dist/bin/x86_64/` 就是给雷电（x86_64）用的，直接 push |

**不含**：游戏本体、账号、几百 MB 的原始采集（`.cap/*.jsonl`）、
`models/opp_walk*.npz` 那类 5 GB 级的中间内存 dump。

---

## 二、最快的入门路径（不需要设备）

```bash
# 1. 看数据集长什么样
python -c "import numpy as np; d=np.load('data/bc_atk_v12_obs42.npz');
print({k:d[k].shape for k in d.files})"

# 2. 池化 5 折交叉验证（这是主评测，约 2~4 分钟）
cd .
CV_BASE=data/bc_atk_v12_obs42.npz CV_HIST=data/bc_atk_v12_hist70.npz \\
  python .tmp/cv_pool.py

# 3. 增量配对：新采的数据到底有没有用（同一份 val，只改训练集）
CV_OLD=data/bc_atk_v9_obs42.npz CV_NEW=data/bc_atk_v12_obs42.npz \\
  python .tmp/cv_incr.py
```

`.tmp/` 里是本轮所有分析脚本，`cv_pool.py` / `cv_time.py` / `cv_incr.py`
三个是评测骨架，其余是一次性诊断（文件名即用途）。

---

## 三、要接设备的话

### 3.1 环境

- 雷电模拟器 14，分辨率 **2560×1440**，Android 已 root
- `adb` 在 `D:/leidian/LDPlayer14/adb.exe`（改路径就设环境变量 `LD_ADB`）
- Python 3.11 + numpy + torch + opencv-python + Pillow

### 3.2 设备侧工具

`device/*.c` 是源码，`dist/bin/x86_64/` 是编译好的（雷电是 x86_64）：

```bash
adb push dist/bin/x86_64/nrtact   /data/local/tmp/
adb push dist/bin/x86_64/nrtread  /data/local/tmp/
adb shell "chmod 755 /data/local/tmp/nrt*"
adb shell "su -c '/data/local/tmp/nrtact --tcp 9701 &'"
adb shell "su -c '/data/local/tmp/nrtread --tcp 9703 --pid \$(pidof com.tencent.KiHan) &'"
adb forward tcp:9701 tcp:9701
adb forward tcp:9703 tcp:9703
```

**或者直接用现成的重启入口**（推荐）：
```bash
cd runtime && python -c "import arena; arena.restart_daemons(<游戏pid>)"
```

### 3.3 定位内存（游戏更新后必须重做）

游戏每次大版本更新，堆基址和类元数据偏移都会变，三张表全部作废：

```bash
cd runtime
python ../prog/locate2.py --write     # 坐标（9 槽 Q32 指纹，输出 models/transform.json）
python htable.py --probe              # 血量（models/hp_side.json）
python -c "import nrt_state; nrt_state.read(with_orbs=True)"  # 奥义点表
```

### 3.4 采集

```bash
cd runtime
python -u autoplay.py --run 400 --tag myrun --episodes 6 --hz 10 \\
       --ninja sasuke --bc-ckpt ../ckpt/_v9h_s0.pt
```

产物落 `.cap/teach-<月日>-<时分秒>-<tag>.jsonl`，每行一拍，40 个字段
（`obs24/obs34/obs42`、`action`、`loc`、`dmg`、`why`、`bc_act` …）。

### 3.5 监控面板

```bash
cd runtime && python -u monitor.py --port 8771
# 浏览器开 http://127.0.0.1:8771/
```

**面板只读磁盘文件、零设备连接**，所以可以和采集同时跑（这点很关键：
设备侧 `nrtread` 是串行 accept，两个客户端会互相抢连接）。
它显示：采集进度、出招率、逐招命中率、动作分布、双方实时位置俯视图、
血量条、双方奥义点、各招剩余 CD、缓存表 pid 一致性、数据集与评估指标。

---

## 四、踩过的坑（省你几天）

1. **`adb shell` 会把 `\\n` 改成 `\\r\\n`**。读内存必须用 `adb exec-out`，
   否则对象头会读成左移 8 位的错值，`head == klass` 永远不成立。
2. **`adb shell input swipe` 在新版本里游戏不消费**。能 tap、能 keyevent，
   但拖摇杆无效 —— 走位只能走 `nrtact` 的 uinput 虚拟触摸屏。
3. **`nrtclass --class` 会被腾讯 TP 判成作弊直接杀进程**（`libzyte.so`
   已就位时，扫 4 MB 分块 = 触发）。改用纯 `dd` 通道按指纹扫。
4. **`nrtunity --diff` 会连做两趟全量扫描，也杀进程**。单趟安全，两趟死。
5. **`mCurrentFocus` 判不了登录成功**：登录页本身就在 `KiHan.MainActivity`
   里，必须靠截图/像素判据。
6. **登录页点不动是因为协议复选框没勾**，不是坐标错。
7. **`--hist` 必须和 `--use-obs42` 一起用**，单独跑会把维度退回 24+28=52
   而不是 42+28=70，A/B 结果直接作废。
8. **不能用不同数据集的 macro-recall 互相比**（类别集合、每类分母都不同）。
   要回答「新数据有没有用」只有一种设计：固定同一份 val，只改训练集。
9. **单次 15% 留出的 macro-recall 摆动 ≈ 1/类数 ≈ 0.06，比信号还大**。
   必须池化 K 折 + 配对设计，先测 seed 噪声底，再用 2σ 判据。

完整的踩坑表在 `HANDOFF_1112.md` 第四节（9 条）。

---

## 五、目录

```
runtime/     采集器、决策层、内存读写、监控面板（核心都在这）
train/       建集、训练、评估、各种审计脚本
prog/        一次性探针（内存定位、坐标系标定、界面判据）
device/      设备侧 C 工具源码（14 个）
dist/bin/    编译好的二进制（aarch64 / x86_64）
models/      各种标定表与配置（json，< 1 MB）
data/        BC 数据集（npz）
ckpt/        模型权重与评估结果
docs/        设计与取证文档（BC_SCORE_FORENSICS / COORD_Q32 / OBS_AIR_SUB 必读）
```

`docs/` 里优先看这四份：

- `BC_SCORE_FORENSICS.md`（818 行）—— 所有评测口径、被否证的假设、为什么
- `COORD_Q32.md`（461 行）—— 坐标怎么定位的，五次回归的完整取证
- `OBS_AIR_SUB.md`（165 行）—— 观测里「对手倒地」与「替身 CD」两维的真假
- `LIVE_PANEL_FIX.md` —— 监控面板三项读数的真因；★ 第三章的
  **纵深轴 bug（`y = z + √2·h` 被当成纵深）** 影响历史 54% 的 `loc.dist`，
  接手的人先读这一章再碰任何与距离相关的代码。
"""


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=None)
    ap.add_argument("--with-data", type=int, default=0,
                    help="每个采集样本带前 N 行（0 = 不带）")
    a = ap.parse_args()

    stamp = time.strftime("%Y%m%d-%H%M")
    out = a.out or os.path.join(ROOT, "dist", "naruto-ai-deliver-%s.zip" % stamp)
    items = collect(a.with_data)
    total = sum(sz for _r, _f, sz in items)

    print("[pack] %d 个文件 / %.1f MB 原始" % (len(items), total / 1e6))
    os.makedirs(os.path.dirname(out), exist_ok=True)
    n = 0
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
        z.writestr("README_DELIVER.md", README.encode("utf-8"))
        for rel, full, sz in items:
            arc = "naruto-ai/" + rel
            if a.with_data and rel.startswith("samples/"):
                # 截断写：只取前 N 行，让别人能跑通链路就够
                with open(full, "r", encoding="utf-8", errors="replace") as f:
                    buf = []
                    for i, line in enumerate(f):
                        if i >= a.with_data:
                            break
                        buf.append(line)
                z.writestr(arc, "".join(buf).encode("utf-8"))
            else:
                try:
                    z.write(full, arc)
                except OSError as e:
                    print("  ! 跳过 %s：%s" % (rel, e))
                    continue
            n += 1
            if n % 50 == 0:
                print("  ... %d/%d" % (n, len(items)))
    sz = os.path.getsize(out)
    print("[pack] 完成 %d 个文件" % (n + 1))
    print("[pack] %s  (%.1f MB)" % (out, sz / 1e6))
    return 0


if __name__ == "__main__":
    sys.exit(main())
