# -*- coding: utf-8 -*-
"""probe_uprobe.py —— 验证这台内核能不能挂 uprobe（tracefs 路线）。

动机：找 `state_normalized[1008]` 的被动扫描路线已经全线判死；
soft-dirty 页追踪也判死（内核没编 CONFIG_MEM_SOFT_DIRTY，见 probe_softdirty.py）。
剩下最直接的一条：**在 `Local_AI_Service_Inference` 上挂 uprobe，
把入参寄存器抓出来** —— 入参就是 AgentInferState 的指针，
后面就变成普通的内存读，不需要任何 hook。

这台机器的坑：
  - `kprobe_events` 不存在（没编 CONFIG_KPROBE_EVENTS）；
  - 但 `uprobe_events` 存在，且 root 可写；
  - tracefs 在 `/sys/kernel/tracing`（`/sys/kernel/debug/tracing` 是空的）。
"""

import relaunch as R

PID = int(R.pid())
T = "/sys/kernel/tracing"
SO = ("/proc/%d/root/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
      "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libLocalAIService.so" % PID)


def sh(cmd):
    r = R.su(cmd)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


print("[uprobe] pid =", PID)

print("\n--- 0. 清空历史探针 ---")
print(sh("cd %s && : > uprobe_events 2>&1; wc -l < uprobe_events" % T))

print("\n--- 1. 挂 Inference 探针（抓 x0..x7）---")
cmd = ("cd %s && echo 'p:ai_inf %s:0xdaa30 x0=%%x0 x1=%%x1 x2=%%x2 x3=%%x3 x4=%%x4' "
       "> uprobe_events 2>&1; echo RC=$?" % (T, SO))
print(sh(cmd))
print("uprobe_events 内容:")
print(sh("cat %s/uprobe_events" % T))
print("events/uprobes 目录:")
print(sh("ls %s/events/uprobes 2>&1 | head" % T))

print("\n--- 2. 开 trace 并制造一次调用 ---")
print(sh("cd %s && echo 1 > events/uprobes/ai_inf/enable 2>&1; echo RC=$?" % T))
print(sh("cd %s && echo 1 > tracing_on; cat tracing_on" % T))
print("trace_pipe 里有内容吗（清空前）:")
print(sh("wc -c < %s/trace" % T))
print("\n--- 3. trace 头部 ---")
print(sh("head -c 1200 %s/trace" % T))
