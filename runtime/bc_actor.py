# -*- coding: utf-8 -*-
"""bc_actor.py —— 把训练好的 BC 网络接成「线上可调用的一次推理」。

为什么需要这一层
----------------
训练侧（`train/build_bc_atk.py --hist`）拼出来的 obs70 是
`obs42 维 + hist28 维`，而 hist28 是**跨行累积**出来的：

    hist[prev_act] = 1            # 上一拍「按键」动作（走位/静止不算）
    hist[27] = min(1, gap/64)     # 距上次按键的行数

线上 `runtime/` 里只有 `obs24`（`nrt_env.STATE_DIM=24`）与 `obs42`
（`autoplay.py` 里现拼），**没有任何地方维护 hist28**。所以
`ckpt/_v9h_s0.pt`（in_dim=70）目前只能在离线 npz 上评估，
无法直接对局 —— 这正是「训练分数涨了但线上没用」的缝隙。

本模块做三件事：
1. `HistState`：逐拍维护 prev_act / gap，**编码与 build_bc_atk 完全一致**
   （同一局内累积、ep 变即清零、只数非走位动作）。
2. `Obs70`：`obs42 + hist28` → float32(70)，带维度与值域校验。
3. `BCActor`：加载 ckpt（复用 `train.eval_bc.load_net`，按 ckpt 推断 in_dim），
   `act(obs42)` → 动作索引；`probe(obs42)` → top-k 概率，便于人工核对。

一致性自检（不需要设备）
------------------------
`py -u bc_actor.py --npz ../data/bc_atk_v9_hist.npz --ckpt ../ckpt/_v9h_s0.pt`

它用 npz 里的 states[:, :42] 逐行喂给 `BCActor`，让 HistState 自己重建 hist28，
再与 npz 里现成的 states[:, 42:70] 逐元素比对。两份编码若不一致，
说明线上重建口径与建集口径已经漂移 —— 这是最容易静默出错的地方
（第十一节 11.2 的跨文件行号 bug 就是这么来的）。
"""
import argparse
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, "train"))
sys.path.insert(0, HERE)

import numpy as np

OBS42_DIM = 42
# ★ 2026-12-12：obs44 = obs34 + 对手 10 个 CD 就绪位（见 runtime/obs_opp.py）。
#   它不是 obs42 的超集（obs42 = obs40 + 2 空气维，obs44 = obs34 + 对手 10 位），
#   所以必须**单独一档**，不能靠拼 hist 得到。用户 m16187 定的必要项：
#   「对手的 CD 还是很有必要的，不然 ai 怎么决策下一步该干什么呢？」
OBS44_DIM = 44
HIST_DIM = 28
OBS70_DIM = OBS42_DIM + HIST_DIM
MV_DIM = 9                      # --hist-move：上一拍 0..8 的 one-hot
OBS79_DIM = OBS70_DIM + MV_DIM
GAP_CLIP = 64.0
MOVE = set(range(0, 9))         # 0..8 = move/still，不算「按键」
FIRST_ACT = 9                   # 9..26 才是按键动作


class HistState:
    """逐拍维护 hist28 的累积状态（与 build_bc_atk 的 --hist 同口径）。"""

    def __init__(self):
        self.reset()

    def reset(self):
        self.prev_act = -1
        self.gap = None          # None = 本局还没按过键
        self.prev_move = -1      # ★ --hist-move：上一拍 0..8（出招帧不更新它）

    def step(self, action, ep=None, last_ep=None):
        """返回**当前这一拍**该用的 hist28（用上一步的历史，不含本拍答案）。

        `action` 是本拍已经执行的动作。调用顺序必须是「先取 hist → 再执行 →
        再 step」，否则等于把答案写进特征。这里的签名让调用方显式传 ep，
        以便局间自动清零。
        """
        if ep is not None and last_ep is not None and ep != last_ep:
            self.reset()
        h = np.zeros(HIST_DIM, dtype=np.float32)
        if 0 <= self.prev_act < 27:
            h[self.prev_act] = 1.0
        h[27] = 0.0 if self.gap is None else max(0.0, min(1.0, self.gap / GAP_CLIP))
        return h

    def advance(self, action, ep=None, last_ep=None):
        """执行完本拍动作后调用，更新内部历史。"""
        if ep is not None and last_ep is not None and ep != last_ep:
            self.reset()
            # 新局第一拍也要把它记进历史
        a = int(action)
        if a not in MOVE:
            self.prev_act = a
            self.gap = 0.0
        elif self.gap is not None:
            self.gap += 1.0
        # ★ --hist-move：只在 move/still（0..8）时更新，出招帧不更新。
        #   与 `train/build_bc_atk.py:799` 逐字一致（`if 0 <= int(act) <= 8`）。
        #   理由：出招时摇杆往往还按着，把出招帧写成 prev_move 会让
        #   「上一拍在走」这个信号在连招中途被抹掉。
        if 0 <= a <= 8:
            self.prev_move = a
        return self.prev_act

    def move_hist(self):
        """返回当前这一拍该用的 9 维 prev_move one-hot（用**上一拍**的值）。"""
        m = np.zeros(MV_DIM, dtype=np.float32)
        if 0 <= self.prev_move <= 8:
            m[self.prev_move] = 1.0
        return m


def build_obs70(obs42, hist28):
    """拼接并校验。返回 float32 (70,)；任何异常返回 None（调用方据此跳过本拍）。"""
    if obs42 is None or hist28 is None:
        return None
    v = np.asarray(obs42, dtype=np.float32).reshape(-1)
    h = np.asarray(hist28, dtype=np.float32).reshape(-1)
    if v.size != OBS42_DIM or h.size != HIST_DIM:
        return None
    out = np.concatenate([v, h]).astype(np.float32)
    if out.size != OBS70_DIM:
        return None
    if not np.isfinite(out).all():
        return None
    return out


def build_obs79(obs42, hist28, mv9):
    """`obs42 + hist28 + prev_move one-hot(9)` → float32(79)。

    对应 `train/build_bc_atk.py --hist --hist-move`（第二十二章 H12）。
    拼接顺序在建集侧是 `S(42) → HS(28) → HC → HM(9)`，
    没开 `--hist-coarse` 时就是 `obs42|hist28|mv9`。
    """
    o = build_obs70(obs42, hist28)
    if o is None or mv9 is None:
        return None
    m = np.asarray(mv9, dtype=np.float32).reshape(-1)
    if m.size != MV_DIM:
        return None
    out = np.concatenate([o, m]).astype(np.float32)
    if out.size != OBS79_DIM or not np.isfinite(out).all():
        return None
    return out


def build_in(obs42, hist28, mv9, in_dim, obs44=None):
    """按 ckpt 的 in_dim 选拼接方式。**不要**在调用方手写 if/else ——
    2026-11-12 那次「喂 70 维给 42 维权重、probe 静默返回 None」就是
    调用方自己判断维度写漏了一处。
    """
    d = int(in_dim or 0)
    if d == OBS44_DIM:
        # obs44 = obs34 + 对手 10 位（不是 obs42 的超集），只能整条传进来。
        if obs44 is None:
            return None
        v = np.asarray(obs44, dtype=np.float32).reshape(-1)
        if v.size != OBS44_DIM or not np.isfinite(v).all():
            return None
        return v
    if d == OBS42_DIM:
        if obs42 is None:
            return None
        v = np.asarray(obs42, dtype=np.float32).reshape(-1)
        if v.size != OBS42_DIM or not np.isfinite(v).all():
            return None
        return v
    if d == OBS70_DIM:
        return build_obs70(obs42, hist28)
    if d == OBS79_DIM:
        return build_obs79(obs42, hist28, mv9)
    return None


class BCActor:
    """薄封装：ckpt → 一次前向。找不到 ckpt 时 `ok=False`，调用方走规则专家。"""

    def __init__(self, ckpt=None, hidden=0, verbose=True):
        self.ok = False
        self.net = None
        self.in_dim = 0
        self.n_cls = 0
        self.ckpt = ckpt
        if not ckpt or not os.path.exists(ckpt):
            if verbose:
                print("[bc] 无 ckpt（%s），不启用" % ckpt)
            return
        try:
            import torch
            from eval_bc import load_net
            # hidden=0 → load_net 按 ckpt 推断；in_dim=0 同理
            self.net = load_net(ckpt, hidden, in_dim=0)
            self.net.eval()
            self.in_dim = int(self.net.trunk[0].weight.shape[1])
            self.n_cls = int(self.net.pi.weight.shape[0])
            self.ok = True
            if verbose:
                print("[bc] 载入 %s  in_dim=%d  n_cls=%d"
                      % (os.path.basename(ckpt), self.in_dim, self.n_cls))
        except Exception as e:
            if verbose:
                print("[bc] 载入失败：%r" % (e,))

    def probe(self, obs, k=3):
        """返回 (probs ndarray, topk [(idx, p)])；失败返回 (None, [])。"""
        if not self.ok:
            return None, []
        import torch
        v = np.asarray(obs, dtype=np.float32).reshape(-1)
        if v.size != self.in_dim:
            return None, []
        with torch.no_grad():
            lg, _ = self.net(torch.from_numpy(v).unsqueeze(0))
            p = torch.softmax(lg, 1)[0].numpy()
        order = np.argsort(-p)[:k]
        return p, [(int(i), float(p[i])) for i in order]

    def act(self, obs, legal=None):
        """返回动作索引；`legal` 给了就只在其中取 argmax。失败返回 None。"""
        p, _ = self.probe(obs, k=1)
        if p is None:
            return None
        if legal:
            mask = np.zeros_like(p)
            for i in legal:
                if 0 <= i < len(mask):
                    mask[i] = p[i]
            if mask.sum() <= 0:
                return None
            return int(mask.argmax())
        return int(p.argmax())


# ---------------------------------------------------------------- 自检

def selfcheck(npz, ckpt):
    """用 npz 的 obs42 重建 hist28（与 mv9），与 npz 现成的列逐元素比对。"""
    db = np.load(npz, allow_pickle=True)
    S, A, G = db["states"], db["actions"], db["groups"]
    dim = int(S.shape[1])
    if dim not in (OBS70_DIM, OBS79_DIM):
        print("[chk] npz 是 %d 维（只支持 70 / 79），跳过" % dim)
        return 1
    has_mv = dim == OBS79_DIM
    ref = S[:, OBS42_DIM:OBS70_DIM]
    ref_mv = S[:, OBS70_DIM:OBS79_DIM] if has_mv else None
    hs = HistState()
    got = np.zeros_like(ref)
    got_mv = np.zeros((len(S), MV_DIM), dtype=np.float32) if has_mv else None
    last_g = None
    for i in range(len(S)):
        g = G[i]
        if last_g is not None and g != last_g:
            hs.reset()
        got[i] = hs.step(int(A[i]))
        if has_mv:
            got_mv[i] = hs.move_hist()
        hs.advance(int(A[i]))
        last_g = g

    same = np.abs(got - ref) < 1e-6
    bad_rows = int((~same.all(1)).sum())
    print("[chk] 行数 %d  hist28 逐元素一致 %.4f%%  不一致行 %d"
          % (len(S), 100.0 * float(same.mean()), bad_rows))
    for name, col in (("prev_act one-hot", slice(0, 27)), ("gap", slice(27, 28))):
        m = float(same[:, col].mean())
        print("[chk]   %-16s 一致 %.4f%%" % (name, 100.0 * m))
    # ★ gap 一列必然对不上，这是**口径差异不是 bug**，必须说清楚：
    #   build_bc_atk 里 gap = (行号 i) - (上次按键的行号)，行号是 jsonl 的**原始行**
    #   （含移动/静止行）；而 npz 的 states 已经把移动行丢掉了。本自检只能拿到
    #   过滤后的 A 序列，没有原始行号，因此无法重建同一个 gap。
    #   线上没这个问题：现场每拍都过一遍 HistState.advance()，自增计数天然
    #   等于「距上次按键的拍数」= 原始行号差。
    #   真正需要守护的是 prev_act（99.98% 一致说明 one-hot 口径没漂）。
    if float(same[:, 27:28].mean()) < 0.5:
        print("[chk]   ⓘ gap 列差异属预期（npz 已丢移动行，拿不到原始行号）；"
              "线上按拍自增即等价")
    if bad_rows:
        idx = np.where(~same.all(1))[0][:5]
        for i in idx:
            print("[chk]   行 %d got[0]=%.0f ref[0]=%.0f got[27]=%.4f ref[27]=%.4f act=%d"
                  % (i, got[i, 0], ref[i, 0], got[i, 27], ref[i, 27], int(A[i])))

    # ★ 2026-11-13：`--hist-move` 的 9 维也要自检。这一块不依赖原始行号
    #   （prev_move 只看「上一拍的 0..8」，与行号无关），所以可以要求 100%。
    ok_mv = True
    if has_mv:
        same_mv = np.abs(got_mv - ref_mv) < 1e-6
        bad_mv = int((~same_mv.all(1)).sum())
        print("[chk] prev_move one-hot 逐元素一致 %.4f%%  不一致行 %d"
              % (100.0 * float(same_mv.mean()), bad_mv))
        ok_mv = bad_mv == 0
        if bad_mv:
            ii = np.where(~same_mv.all(1))[0][:5]
            for i in ii:
                print("[chk]   行 %d got=%s ref=%s act=%d"
                      % (i, np.argmax(got_mv[i]), np.argmax(ref_mv[i]), int(A[i])))

    # 网络侧：把重建的输入喂给网络，看与「用 npz 原样特征」的预测是否一致。
    # ★★ 2026-11-13 修：这里原来写死 `build_obs70`，遇到 79 维 ckpt 时
    #    `probe()` 因维度不符返回 None，`continue` 掉 → agree 恒 0、
    #    报「网络预测一致 0/1200 = 0.00%」这种看着像崩了的假告警。
    #    现在统一走 `build_in(..., in_dim)`。
    ac = BCActor(ckpt)
    if not ac.ok:
        print("[chk] ckpt 不可用，跳过网络一致性")
        return 0 if (bad_rows == 0 and ok_mv) else 1
    n = min(len(S), 1200)
    agree = 0
    for i in range(n):
        o1 = build_in(S[i, :OBS42_DIM], ref[i],
                      (ref_mv[i] if has_mv else None), ac.in_dim)
        o2 = build_in(S[i, :OBS42_DIM], got[i],
                      (got_mv[i] if has_mv else None), ac.in_dim)
        p1, _ = ac.probe(o1, k=1)
        p2, _ = ac.probe(o2, k=1)
        if p1 is None or p2 is None:
            continue
        agree += int(int(p1.argmax()) == int(p2.argmax()))
    print("[chk] 网络 top1 预测一致 %d/%d = %.2f%%" % (agree, n, 100.0 * agree / max(1, n)))
    # 判定只看 prev_act / prev_move（真实口径指标）；gap 差异已在上方说明为预期。
    ok_prev = float(same[:, 0:27].mean()) > 0.995
    ok_net = (agree / max(1, n)) > 0.95
    print("[chk] 结论：prev_act %s / prev_move %s / 网络预测 %s"
          % ("OK" if ok_prev else "漂了",
             "OK" if ok_mv else "漂了",
             "OK" if ok_net else "偏差大"))
    return 0 if (ok_prev and ok_mv and ok_net) else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--npz", default=os.path.join(ROOT, "data", "bc_atk_v9_hist.npz"))
    ap.add_argument("--ckpt", default=os.path.join(ROOT, "ckpt", "_v9h_s0.pt"))
    a = ap.parse_args()
    rc = selfcheck(a.npz, a.ckpt)
    out = {"npz": os.path.basename(a.npz), "ckpt": os.path.basename(a.ckpt), "rc": rc}
    p = os.path.join(ROOT, "ckpt", "_bc_actor_selfcheck.json")
    json.dump(out, open(p, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
    print("[chk] 写 %s" % p)
    sys.exit(rc)


if __name__ == "__main__":
    main()
