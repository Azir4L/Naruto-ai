# -*- coding: utf-8 -*-
"""probe_fetcharg.py —— 判定这台内核的 uprobe 到底支不支持 fetcharg。

前一轮的结论（`probe_uprobe4.py`）有一个致命混淆：探针挂的是
`libLocalAIService.so:0xdaa30`，但 pid 2187（训练场）里**这个 so 根本没被映射**
（maps 里 LocalAIService 行数 = 0）。uprobe 挂在未加载的文件上照样 RC=0，
只是永远不触发。所以「6 秒 0 次调用」不能证明 fetcharg 坏。

本脚本把三件事分开测，结论才有意义：
  1. 挂到**确定已加载且高频调用**的函数上（libc 的 malloc/free），
     先确认 plain 探针能抓到事件；
  2. 在同一条探针上加 `$arg1`，看能否抓到参数；
  3. 试 `%x0`（x86 风格寄存器名）与 `$stack0` 的差异。
"""

import base64

import relaunch as R

PID = int(R.pid())
T = "/sys/kernel/tracing"


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def put(line):
    b64 = base64.b64encode((line + "\n").encode()).decode()
    su("echo %s | base64 -d > /data/local/tmp/up.txt" % b64)
    return su("cd %s && cat /data/local/tmp/up.txt > uprobe_events; echo RC=$?" % T)


def clear(name):
    su("cd %s && echo 0 > events/uprobes/%s/enable 2>/dev/null" % (T, name))
    su("cd %s && echo -:%s > uprobe_events 2>/dev/null" % (T, name))


def run_case(name, line, secs=3.0):
    import time
    su("cd %s && : > uprobe_events" % T)
    out = put(line)
    ok = "RC=0" in out
    print("%-12s 挂载 %-5s %s" % (name, "OK" if ok else "FAIL",
                                  "" if ok else out.replace("\n", " | ")[:110]))
    if not ok:
        clear(name)
        return
    en = su("cd %s && echo 1 > events/uprobes/%s/enable 2>&1; echo RC=$?" % (T, name))
    su("cd %s && echo > trace; echo 1 > tracing_on" % T)
    time.sleep(secs)
    su("cd %s && echo 0 > tracing_on" % T)
    tr = su("cat %s/trace" % T)
    hits = [l for l in tr.splitlines() if ("%s:" % name) in l]
    print("             enable=%s  事件 %d 条" % (en.replace("\n", " ")[:20], len(hits)))
    for l in hits[:2]:
        print("             ", l.split(": ", 1)[-1][:120])
    clear(name)


print("[fetcharg] pid =", PID)

# 1) libc malloc：确定已加载、必然高频
run_case("m_plain", "p:m_plain malloc", 3.0)

# 2) 同一个函数 + $arg1
run_case("m_a1", "p:m_a1 malloc size=$arg1", 3.0)

# 3) x86 风格寄存器名
run_case("m_rx", "p:m_rx malloc size=%x0", 3.0)

# 4) 带类型标注
run_case("m_a1u", "p:m_a1u malloc size=$arg1:u64", 3.0)

# 5) 栈
run_case("m_st", "p:m_st malloc size=$stack0", 3.0)

print("\n[fetcharg] 残留:", repr(su("cat %s/uprobe_events" % T)[:200]))
