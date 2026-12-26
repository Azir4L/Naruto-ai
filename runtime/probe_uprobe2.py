# -*- coding: utf-8 -*-
"""probe_uprobe2.py —— 换几种 fetcharg 写法，看这台内核的 uprobe 能不能挂上。

`uprobe_events` 用「文件:偏移」形式写进去会报 `Unknown id: <path>:0xdaa30`
—— 那句话实际是**上一行 echo 的残留报错**，不是这一行。所以要一步步看
每行到底写了什么、退出码多少。
"""

import relaunch as R

PID = int(R.pid())
T = "/sys/kernel/tracing"
SO = ("/proc/%d/root/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
      "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libLocalAIService.so" % PID)


def sh(cmd):
    r = R.su(cmd)
    return ((getattr(r, "stdout", "") or "") + (getattr(r, "stderr", "") or "")).strip()


print("[uprobe2] pid =", PID)
sh("cd %s && : > uprobe_events" % T)

VARIANTS = [
    ("plain", ""),
    ("arg1", " a0=$arg1"),
    ("plus", " a0=+0($arg1):u64"),
    ("reg", " a0=%x0"),
]

for tag, extra in VARIANTS:
    line = "p:t_%s %s:0xdaa30%s" % (tag, SO, extra)
    # 用单引号包住整条 echo，避免 shell 解释 $arg1
    out = sh("cd %s && echo '%s' > uprobe_events; echo RC=$?" % (T, line))
    print("%-6s -> %s" % (tag, out.replace("\n", " | ")[:180]))
    sh("cd %s && echo '-:t_%s' > uprobe_events 2>/dev/null" % (T, tag))

print("\n残留 uprobe_events:")
print(sh("cat %s/uprobe_events" % T)[:400] or "(空)")

print("\n--- 直接看 tracefs 支持的语法提示 ---")
print(sh("cat %s/README" % T)[:600])
