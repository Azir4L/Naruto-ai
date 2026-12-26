# -*- coding: utf-8 -*-
"""probe_uprobe3.py —— 修正 shell 引号后再试 uprobe。

前两次全灭的根因是**引号**，不是内核不支持：
    relaunch.su(cmd) == adb shell "su -c '<cmd>'"
所以 cmd 里再出现单引号（`echo 'p:t1 ...'`）会把 `su -c` 的引号提前闭合，
真正执行的变成 `echo p:t1 SO:0xdaa30 > uprobe_events; echo RC=$?` 这种碎片，
报错文本里那个 `> uprobe_events; echo RC=$?` 就是证据。

改法：探针定义先写进 /data/local/tmp/uprobe.txt，再 `cat` 重定向进去；
`$arg1` 之类的 fetcharg 一律用单引号保护在设备侧文件里，不经过 su -c。
"""

import relaunch as R

PID = int(R.pid())
T = "/sys/kernel/tracing"
SO = ("/proc/%d/root/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
      "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libLocalAIService.so" % PID)


def sh(cmd, timeout=60):
    r = R.sh(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


def su(cmd, timeout=60):
    r = R.su(cmd, timeout=timeout)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


print("[uprobe3] pid =", PID)
su("cd %s && : > uprobe_events" % T)

VARIANTS = [
    ("plain", "p:t1 %s:0xdaa30" % SO),
    ("arg1", "p:t2 %s:0xdaa30 a0=$arg1" % SO),
    ("reg", "p:t3 %s:0xdaa30 a0=%%x0" % SO),
    ("off", "p:t4 %s:0xdaa30 a0=+0($arg1):u64" % SO),
]

for tag, line in VARIANTS:
    # 用双引号把内容写进设备文件（内容里没有双引号、没有 $ 展开风险靠 base64 更稳）
    import base64
    b64 = base64.b64encode((line + "\n").encode()).decode()
    su("echo %s | base64 -d > /data/local/tmp/uprobe.txt" % b64)
    out = su("cd %s && cat /data/local/tmp/uprobe.txt > uprobe_events; echo RC=$?" % T)
    print("%-6s -> %s" % (tag, out.replace("\n", " | ")[:180]))
    su("cd %s && echo -:t1 > uprobe_events 2>/dev/null; echo -:t2 > uprobe_events 2>/dev/null; "
       "echo -:t3 > uprobe_events 2>/dev/null; echo -:t4 > uprobe_events 2>/dev/null" % T)

print("\n残留 uprobe_events:", repr(su("cat %s/uprobe_events" % T)[:300]))
print("events 目录:", repr(su("ls %s/events | tr '\\n' ' '" % T)[:400]))
