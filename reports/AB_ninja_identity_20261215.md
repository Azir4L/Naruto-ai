# 真实 resID 身份特征接入 + A/B（2026-12-15）

- 目标：把真实忍者 resID 作为一热身份特征接入「一份数据」训练与实时 AI；旧语料指纹/None 落 UNK，不按忍者拆集。
- 实现：runtime/ninja_identity.py（词表+编码+从行取 self resID）；scripts/live_to_npz.py --use-ninja（base 35 维 + 身份 5 维 = 40 维，词表 4 个真实 resID + UNK）；scripts/train_ui_model.py 保存并校验 meta.ninja_dim/ninja_vocab；runtime/ai_worker.py 模型加载/在线观测接入同一词表；runtime/ui_server.py 兼容性检查、数据集摘要、构建命令自动带 --use-ninja；界面文案显示「35 维状态+真实忍者身份」。
- 数据：4450 样本 / 113 组 / 32 session；已知真实身份 1836（41.3%），旧指纹 UNK 2614（58.7%）。词表：90114_p、90448_1、90464、99079_1_p。
- 当前模型：ckpt/ui_live35.pt（meta in_dim=40 / n_cls=17 / ninja_dim=5）；seed0 50 epochs val_acc=0.1606 / val_balacc=0.1573 / majority=0.1774。旧 35 维模型备份在 .tmp/backup_ninja/。
- 受控 A/B：固定 rng20261214 划分，17 验证组 / 654 样本（known 440，unknown 214），训练 3796 样本，8 seeds × 50 epochs，同架构同超参。
  - 总体准确率：X35 0.1514±0.0082 → X40 0.1569±0.0094，Δ=+0.0055±0.0137（2sd=0.0273，噪声内）。
  - 平衡准确率：X35 0.1599±0.0151 → X40 0.1488±0.0133，Δ=-0.0111±0.0256（2sd=0.0512，噪声内）。
  - known acc Δ=+0.0088±0.0122（2sd=0.0245，噪声内）；known bal Δ=-0.0106±0.0163（2sd=0.0327，噪声内）；unknown 子集亦噪声内。
- 结论：身份特征全链路已通、旧 35 维模型仍兼容；但在当前数据上未取得统计显著提升。限制：58.7% 旧样本是 UNK，已知识别集中在 90448_1（1164/1836），仅 4 个 resID。下一步应采集更多不同忍者的新局后再 A/B 重判。
- 复现：.tmp/_ab_ninja_identity.py → .tmp/_ab_ninja_identity.json（59.5s）。
