import io
import re
import sys

p = "nrtunity.c"
src = io.open(p, encoding="utf-8").read()
orig = src

# ---------------------------------------------------------------- 1) 全局 arena 开关
anchor = "static int g_strict = 1;"
assert anchor in src, "g_strict anchor missing"
arena_decl = (
    "/* ---- 决斗场包围盒 ----\n"
    " * 社区资料 + 实测内存读数一致：X 轴约 10 个身位（世界 x ∈ [-9.4, 10.5]）、\n"
    " * Z 轴约 4 个身位（z ∈ [-4.6, 2.6]）、Y 是高度（-4.3 ~ 1.9）。\n"
    " * 加这层过滤能把 15 万个 transform 候选砍到几百个 —— 相机矩阵、粒子、\n"
    " * 骨骼常量表的分量动辄几十上百，直接出局。\n"
    " */\n"
    "static int g_arena = 0;\n"
    "static float g_ax = 12.0f, g_aylo = -6.5f, g_ayhi = 6.5f, g_az = 6.0f;\n"
)
src = src.replace(anchor, arena_decl + anchor, 1)

# ---------------------------------------------------------------- 2) collect 里过滤
old_emit = "                if (n < cap) {\n                    out[n].addr = base + (uint64_t)off;"
new_emit = (
    "                if (g_arena) {\n"
    "                    if (px < -g_ax || px > g_ax) continue;\n"
    "                    if (pz < -g_az || pz > g_az) continue;\n"
    "                    if (py < g_aylo || py > g_ayhi) continue;\n"
    "                    if (px == 0.0f && py == 0.0f && pz == 0.0f) continue;\n"
    "                }\n"
    "                if (n < cap) {\n"
    "                    out[n].addr = base + (uint64_t)off;"
)
assert old_emit in src, "emit anchor missing"
src = src.replace(old_emit, new_emit, 1)

# ---------------------------------------------------------------- 3) CLI
old_cli = '        else if (!strcmp(argv[i], "--loose")) g_scale1 = 0;'
new_cli = (
    '        else if (!strcmp(argv[i], "--loose")) g_scale1 = 0;\n'
    '        else if (!strcmp(argv[i], "--arena")) g_arena = 1;\n'
    '        else if (!strcmp(argv[i], "--ax") && i + 1 < argc) g_ax = (float)atof(argv[++i]);\n'
    '        else if (!strcmp(argv[i], "--az") && i + 1 < argc) g_az = (float)atof(argv[++i]);'
)
assert old_cli in src, "cli anchor missing"
src = src.replace(old_cli, new_cli, 1)

# ---------------------------------------------------------------- 4) 行缓冲加大
# 96 个地址 × 每个约 45 字符 > 2048，会把输出截断成非法 JSON。
src = src.replace("                char line[2048];", "                char line[8192];", 1)

assert src != orig
io.open(p, "w", encoding="utf-8", newline="\n").write(src)
print("patched: arena=%d, line8192=%s, bytes=%d" % (
    src.count("g_arena"), "char line[8192]" in src, len(src)))
