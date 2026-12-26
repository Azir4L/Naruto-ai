# -*- coding: utf-8 -*-
"""_e1 -- eval_bc.load_net 也按 checkpoint 自动推断 hidden 与 num_actions。

原来只推断 in_dim，hidden 靠 `--hidden`（默认 128），num_actions 走 PolicyNet 默认
22 —— 于是 eval 一个 hidden=256 / 27 类的 checkpoint 必然 size mismatch：
    size mismatch for trunk.0.weight: [256, 42] vs [128, 42]
    size mismatch for pi.weight:      [27, 256] vs [22, 128]
评估脚本崩掉比给出错数字好，但「必须手工对齐三个参数」等于这个工具不可用。
"""
import io, ast

P = "eval_bc.py"
s = io.open(P, encoding="utf-8").read()
old = '''    net = T.PolicyNet(state_dim=(in_dim or T.STATE_DIM), hidden=hidden)
    net.load_state_dict(sd)'''
new = '''    # ★ 2026-11-08：hidden 与 num_actions 也要按 checkpoint 推断。
    #   症状：评估 hidden=256 / 27 类的 ckpt 报
    #     size mismatch for trunk.0.weight: [256,42] vs [128,42]
    #     size mismatch for pi.weight:      [27,256]  vs [22,128]
    #   根因：`in_dim` 已有推断，但 `hidden` 用的是 CLI 默认 128、
    #   `num_actions` 用的是 `train_ppo.NUM_ACTIONS=22`（动作空间早就是 27）。
    #   这里从权重形状反推，CLI 显式传值仍优先。
    if not hidden or int(hidden) == 128:
        for k, v in sd.items():
            if k == "trunk.0.weight" and getattr(v, "dim", lambda: 0)() == 2:
                hidden = int(v.shape[0])
                break
    _n_out = 0
    for k, v in sd.items():
        if k == "pi.weight" and getattr(v, "dim", lambda: 0)() == 2:
            _n_out = int(v.shape[0])
            break
    net = T.PolicyNet(state_dim=(in_dim or T.STATE_DIM), hidden=hidden,
                      num_actions=(_n_out or T.NUM_ACTIONS))
    net.load_state_dict(sd)'''
assert s.count(old) == 1, "anchor %d" % s.count(old)
s = s.replace(old, new)
ast.parse(s)
io.open(P, "w", encoding="utf-8", newline="\n").write(s)
print("patched", len(s))
