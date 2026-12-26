"""修 nrthunt 的 --exact 路由 bug：它会把 g_drop 置 1，于是走差分分支，
do_sample 的 exact 分支从来没被执行过 —— 这是「int32 精确值路线全失败」的真因。

用 io.open(newline="\\n") 写文件，且插入的都是整行，避免之前踩过两次的
「C 源码里的 \\n 被写成真实换行」问题。
"""
import io, os, sys

P = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nrthunt.c")
src = io.open(P, "r", encoding="utf-8", newline="").read()

OLD = ('else if (!strcmp(argv[i], "--exact") && i + 1 < argc) '
       '{ g_exact = atol(argv[++i]); g_i32 = 1; g_drop = 1; }')
NEW = ('else if (!strcmp(argv[i], "--exact") && i + 1 < argc) '
       '{ g_exact = atol(argv[++i]); g_i32 = 1; }')

if OLD not in src:
    # 可能上次已经改过
    if NEW in src:
        print("already patched")
        sys.exit(0)
    print("pattern not found; dumping the --exact line:")
    for ln in src.splitlines():
        if "--exact" in ln:
            print(repr(ln))
    sys.exit(1)

src = src.replace(OLD, NEW, 1)

# 同时把 do_sample 里 exact 模式的值域日志说清楚（便于确认真的进了采样分支）
OLD2 = 'NRT_LOGI("[cand] %ld addresses in [%.3f,%.3f] (%.0f ms)", nc, lo, hi,\n             now_ms() - t0);'
NEW2 = ('if (g_exact)\n        NRT_LOGI("[cand] %ld addresses == %ld (%.0f ms)", nc, g_exact, now_ms() - t0);\n'
        '    else\n        NRT_LOGI("[cand] %ld addresses in [%.3f,%.3f] (%.0f ms)", nc, lo, hi,\n                 now_ms() - t0);')
if OLD2 in src:
    src = src.replace(OLD2, NEW2, 1)

io.open(P, "w", encoding="utf-8", newline="\n").write(src)
print("patched ok")
