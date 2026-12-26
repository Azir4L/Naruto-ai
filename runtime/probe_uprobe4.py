# -*- coding: utf-8 -*-
"""probe_uprobe4.py —— plain 探针能挂上（RC=0），但带 fetcharg 就 xwrite: Invalid argument。

这台内核（5.15.178+ Android）的 uprobe 事件很可能**没编 fetcharg 支持**
（CONFIG_UPROBE_EVENTS 有，但 `$argN` / `%xN` 语法在 arm64 上被裁掉）。
分三种可能逐一排除：
  A) 语法错 → 试 $arg1 / $arg1:u64 / %x0 / $stack0 / +0($stack):u64 全矩阵
  B) 只支持 x86 寄存器名（%ax 之类）→ 试 %x0 与 $arg1 之外的形式
  C) 完全不支持 → 落回 BPF（bpf_trace_printk 在跑，说明 BPF 可用）
"""

import base64

import relaunch as R

PID = int(R.pid())
T = "/sys/kernel/tracing"
SO = ("/proc/%d/root/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
      "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libLocalAIService.so" % PID)


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def put(line):
    b64 = base64.b64encode((line + "\n").encode()).decode()
    su("echo %s | base64 -d > /data/local/tmp/uprobe.txt" % b64)
    return su("cd %s && cat /data/local/tmp/uprobe.txt > uprobe_events; echo RC=$?" % T)


def clear(name):
    su("cd %s && echo -:%s > uprobe_events 2>/dev/null" % (T, name))


print("[uprobe4] pid =", PID)
su("cd %s && : > uprobe_events" % T)

CASES = [
    ("t_plain", "p:t_plain %s:0xdaa30" % SO),
    ("t_a1", "p:t_a1 %s:0xdaa30 a0=$arg1" % SO),
    ("t_a1u", "p:t_a1u %s:0xdaa30 a0=$arg1:u64" % SO),
    ("t_rx", "p:t_rx %s:0xdaa30 a0=%%x0" % SO),
    ("t_rxu", "p:t_rxu %s:0xdaa30 a0=%%x0:u64" % SO),
    ("t_st", "p:t_st %s:0xdaa30 a0=$stack0" % SO),
    ("t_deref", "p:t_deref %s:0xdaa30 a0=+0($arg1):u64" % SO),
    ("t_any", "p:t_any %s:0xdaa30 a0=$arg1 a1=$arg2" % SO),
]

for name, line in CASES:
    out = put(line)
    ok = "RC=0" in out
    print("%-10s %-6s %s" % (name, "OK" if ok else "FAIL", out.replace("\n", " | ")[:120]))
    if ok:
        print("           events/uprobes:", su("ls %s/events/uprobes 2>&1 | tr '\\n' ' '" % T)[:150])
    clear(name)

print("\n最终残留:", repr(su("cat %s/uprobe_events" % T)[:200]))
