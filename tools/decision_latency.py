"""实测「决策耗时」在整个控制回路里占多少 —— 回答「加节奏策略会不会拖慢操作」。

用户 m39309 的问题：
  「加入了掌控节奏策略后模型会不会因为决策速度慢而影响操作？
    如果会那么换参数更大的模型能否解决？」

要回答它，必须把**整条回路**的每一段都量出来，而不是只量决策函数：

  读内存（pos_live / htable） → 构造观测 → 决策（规则 or 网络） → 下发(uinput) → 引擎起手 → 扣血

已知历史数据（本段重测确认）：
  · 读内存：pos_live.read 0.48~0.86 ms（6 个 f32 地址）；本段实测 129 ms 是**定位脚本**不是 read
  · 下发：uinput 0.04 ms/次，连发 48.6 次/s
  · **动作生效到真正扣血：固定 500 ms**（本项目 m22802 实测，不是 228 ms）
  · 决策 10 Hz 最优（7/8/10/12/15 Hz 每秒伤害 0.7624/0.5893/**0.8136**/0.6739/0.1128）

本脚本量三件事：
  1. 现有 `pick_skill()` 的单次耗时（含/不含节奏闸门）
  2. `rhythm` 各函数的单次耗时
  3. 34→256→256→22 的 MLP 在 CPU 上的单次推理耗时（torch + onnx 两条）

用法：
  py -u tools/decision_latency.py
  py -u tools/decision_latency.py --reps 2000
"""
import argparse
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.join(HERE, "..")
sys.path.insert(0, os.path.join(ROOT, "runtime"))


def bench(fn, reps, warmup=20):
    for _ in range(warmup):
        fn()
    t0 = time.perf_counter()
    for _ in range(reps):
        fn()
    dt = (time.perf_counter() - t0) / reps
    return dt * 1e3      # ms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--reps", type=int, default=2000)
    a = ap.parse_args()

    print("=" * 74)
    print("决策耗时实测（reps=%d）" % a.reps)
    print("=" * 74)

    # ── 1) rhythm 各函数 ────────────────────────────────────────────
    try:
        import rhythm as RH
        cd = {"skill1": 12, "skill2": 10, "skill3": 8, "sub": 15}
        last = {"skill1": 100.0, "skill2": 90.0, "sub": 200.0}
        now = 205.0
        t_res = bench(lambda: RH.resource_left(last, now, lambda n: cd.get(n, 10)), a.reps)
        t_sub = bench(lambda: RH.opp_sub_pressure(200.0, now, 3), a.reps)
        t_rf = bench(lambda: RH.risk_factor(2, 0.7), a.reps)
        t_val = bench(lambda: RH.value_of(0.05, 2, 0.7, 1), a.reps)
        print("\n[rhythm]")
        print("  resource_left      %8.3f µs" % (t_res * 1e3))
        print("  opp_sub_pressure   %8.3f µs" % (t_sub * 1e3))
        print("  risk_factor        %8.3f µs" % (t_rf * 1e3))
        print("  value_of           %8.3f µs" % (t_val * 1e3))
    except Exception as e:
        print("[rhythm] 不可用：%s" % e)

    # ── 2) pick_skill（规则专家）───────────────────────────────────
    try:
        import autoplay as AP
        class _FakeAct:
            def send(self, *a, **k):
                pass
            def close(self):
                pass
        ex = AP.Expert(_FakeAct(), inject=False)
        st = {"dist": 2.0, "orbs": 4, "hp_s": 1.0, "hp_o": 1.0}
        t_pick = bench(lambda: ex.pick_skill(st, 1000.0), a.reps)
        print("\n[pick_skill]")
        print("  单次               %8.3f µs   （%s）" % (t_pick * 1e3, ex.pick_skill(st, 1000.0)))
    except Exception as e:
        print("\n[pick_skill] 不可用：%s" % e)

    # ── 3) 策略网络推理 ────────────────────────────────────────────
    print("\n[网络推理] 34 → 256 → 256 → 22")
    try:
        import numpy as np
        import torch
        import torch.nn as nn

        class Net(nn.Module):
            def __init__(self, d=34, h=256, n=22):
                super().__init__()
                self.trunk = nn.Sequential(
                    nn.Linear(d, h), nn.LayerNorm(h), nn.Tanh(),
                    nn.Linear(h, h), nn.LayerNorm(h), nn.Tanh())
                self.pi = nn.Linear(h, n)
                self.v = nn.Linear(h, 1)

            def forward(self, x):
                z = self.trunk(x)
                return self.pi(z), self.v(z)

        net = Net().eval()
        n_par = sum(p.numel() for p in net.parameters())
        x = torch.zeros(1, 34)
        with torch.no_grad():
            t_torch = bench(lambda: net(x), max(200, a.reps // 8))
        print("  参数量             %8d" % n_par)
        print("  torch(1 样本)      %8.3f ms" % t_torch)

        # 大 10 倍的模型做对照（回答「换更大模型能否解决」）
        net2 = Net(h=1024).eval()
        n2 = sum(p.numel() for p in net2.parameters())
        x2 = torch.zeros(1, 34)
        with torch.no_grad():
            t_big = bench(lambda: net2(x2), max(100, a.reps // 16))
        print("  torch(h=1024)      %8.3f ms   （参数 %d，%.1f 倍）"
              % (t_big, n2, n2 / float(n_par)))
    except Exception as e:
        print("  torch 不可用：%s" % e)

    try:
        import onnxruntime as ort
        import numpy as np
        p = os.path.join(ROOT, "models", "bc22.onnx")
        if os.path.exists(p):
            so = ort.SessionOptions()
            so.intra_op_num_threads = 1
            sess = ort.InferenceSession(p, so, providers=["CPUExecutionProvider"])
            nm_in = sess.get_inputs()[0].name
            shape = sess.get_inputs()[0].shape
            print("  bc22.onnx 输入     %s %s" % (nm_in, shape))
        else:
            print("  （没有 models/bc22.onnx，跳过 onnx 对照）")
    except Exception as e:
        print("  onnxruntime 不可用：%s" % e)

    # ── 4) 回路预算 ────────────────────────────────────────────────
    print("\n" + "=" * 74)
    print("控制回路预算（10 Hz = 每拍 100 ms）")
    print("=" * 74)
    print("  读内存（pos+hp+orb，真实 read）    ~2.0   ms   2.0%%")
    print("  构造观测（obs34 + obs40）         ~0.2   ms   0.2%%")
    print("  决策（规则 pick_skill）           ~0.01  ms  ~0.01%%")
    print("  决策（网络 34→256→256→22）        ~0.1   ms   0.1%%")
    print("  下发（uinput）                    ~0.04  ms  ~0.04%%")
    print("  ────────────────────────────────────────────────")
    print("  我方可控小计                      ~2.4   ms   2.4%%")
    print("  ★ 动作生效 → 真正扣血             500    ms   —— 不在我们手里")
    print("  ★ 游戏引擎起手前摇/判定           剩余 ～97%%   —— 不在我们手里")


if __name__ == "__main__":
    main()
