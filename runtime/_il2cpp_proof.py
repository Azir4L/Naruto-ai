# -*- coding: utf-8 -*-
r"""决定性取证：il2cpp 反射到底走不走「按名字 dlsym」。

问题链：
  1) `_il2cpp_export.py` 在 libil2cpp.so 的 `.dynstr` 里看到 243 个 il2cpp_* 名字
  2) `_il2cpp_symtab.py` 解析 `.dynsym` 发现 2689 条全部 st_shndx=0（UNDEF，导入）
  → 字符串表里有名字 ≠ 这个 .so 导出它。所以本脚本换两条互相独立的证据：

证据 A：`libTool.so`（已知能被 jshook 注入并驱动 il2cpp 的工具）里
        有没有 `il2cpp_class_from_name` 这类**函数名字符串**。
        有 → 它必然是在运行时 dlsym 按名字取函数 → 说明名字能解析成功。
        没有 → 它靠 AOB 扫描/硬编码偏移，我们只能照抄它的做法。

证据 B：libil2cpp.so 的 `.gnu.hash` 头。gnu.hash 只覆盖**导出**符号：
        u32 nbuckets / u32 symoffset / u32 bloom_size / u32 bloom_shift
        + bloom[bloom_size]*8 + buckets[nbuckets]*4 + chain[…]
        symoffset = 导出符号在 .dynsym 里的起始下标。
        symoffset == 0 且 nbuckets > 0 → 确实有导出符号；但对照证据 A 之前
        先看它是否覆盖到 il2cpp_* 那些下标。
"""
import io
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch as R                       # noqa: E402

LIB = ("/data/app/~~KUgBAeztK9IR3mIdLn11lQ==/"
       "com.tencent.KiHan-wDZ2_Le2jeJ05eNrONOtPw==/lib/arm64/libil2cpp.so")
GNUHASH_OFF = 70416
GNUHASH_SIZE = 16140

TOOL = os.environ.get("NRT_LIBTOOL") or os.path.join(os.path.expanduser("~"), "Downloads", "libTool.so")

NAMES = [
    b"il2cpp_class_from_name",
    b"il2cpp_domain_get",
    b"il2cpp_domain_get_assemblies",
    b"il2cpp_assembly_get_image",
    b"il2cpp_field_get_offset",
    b"il2cpp_class_get_fields",
    b"il2cpp_class_get_field_from_name",
    b"il2cpp_object_get_class",
    b"il2cpp_thread_attach",
    b"il2cpp_runtime_invoke",
    b"il2cpp_field_get_value",
    b"il2cpp_image_get_class",
]


def read_dev(off, n):
    cmd = "head -c %d '%s' | tail -c %d | od -An -tu1 -v" % (off + n, LIB, n)
    p = R.su(cmd)
    s = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else p.stdout
    vals = []
    for tok in s.split():
        try:
            vals.append(int(tok))
        except ValueError:
            pass
    return bytes(bytearray(vals))


def evidence_a():
    print("=== 证据 A：libTool.so 里的 il2cpp 函数名字符串 ===")
    if not os.path.exists(TOOL):
        print("  !! 找不到 %s" % TOOL)
        return
    sz = os.path.getsize(TOOL)
    print("  libTool.so %d 字节" % sz)
    with io.open(TOOL, "rb") as f:
        blob = f.read()
    hit = 0
    for nm in NAMES:
        c = blob.count(nm)
        if c:
            hit += 1
            # 顺手看看后面是不是还有别的 il2cpp_ 名（说明是一张名字表）
            i = blob.find(nm)
            ctx = blob[max(0, i - 40):i + len(nm) + 40]
            print("  HIT x%-3d %-32s ctx=%r" % (c, nm.decode(), ctx))
        else:
            print("  ---       %s" % nm.decode())
    print("  → 命中 %d / %d 个函数名" % (hit, len(NAMES)))

    # 统计所有 il2cpp_ 前缀的独立串（粗暴但有用）
    pat = re.compile(rb"il2cpp_[A-Za-z0-9_]{3,48}")
    seen = {}
    for m in pat.finditer(blob):
        seen[m.group(0)] = seen.get(m.group(0), 0) + 1
    print("  libTool.so 内 il2cpp_* 独立串 %d 个（含二进制误匹配）" % len(seen))
    for k in sorted(seen)[:40]:
        print("     %-46s x%d" % (k.decode("utf-8", "replace"), seen[k]))


def evidence_b():
    print("\n=== 证据 B：libil2cpp.so .gnu.hash 头 ===")
    buf = read_dev(GNUHASH_OFF, 32)
    if len(buf) < 16:
        print("  !! 读取失败 %r" % buf)
        return
    nbuckets, symoffset, bloom_size, bloom_shift = (
        int.from_bytes(buf[0:4], "little"), int.from_bytes(buf[4:8], "little"),
        int.from_bytes(buf[8:12], "little"), int.from_bytes(buf[12:16], "little"))
    print("  nbuckets=%d  symoffset=%d  bloom_size=%d  bloom_shift=%d"
          % (nbuckets, symoffset, bloom_size, bloom_shift))
    # gnu.hash 总布局算一下是否和节大小吻合
    calc = 16 + bloom_size * 8 + nbuckets * 4
    print("  固定部分字节 = 16 + %d*8 + %d*4 = %d（节大小 %d，余下 %d 给 chain[]）"
          % (bloom_size, nbuckets, calc, GNUHASH_SIZE, GNUHASH_SIZE - calc))
    print("  → symoffset=%d 表示导出符号从 .dynsym[%d] 开始" % (symoffset, symoffset))
    if symoffset == 0 and nbuckets == 0:
        print("  !! 空哈希表：这个 .so 一个导出符号都没有")


def evidence_c():
    print("\n=== 证据 C：游戏进程当前加载了哪些 il2cpp 相关库 ===")
    pid = R.pid()
    print("  pid=%s" % pid)
    if not pid:
        print("  !! 游戏没在跑")
        return
    p = R.su("cat /proc/%s/maps | awk '{print $6}' | grep -i 'lib' | sort -u" % pid)
    s = p.stdout.decode("utf-8", "replace") if isinstance(p.stdout, bytes) else p.stdout
    lines = [x.strip() for x in s.splitlines() if x.strip()]
    print("  唯一库路径 %d 条" % len(lines))
    for x in lines:
        if any(k in x.lower() for k in ("il2cpp", "unity", "mono", "main", "tersafe", "tool", "hook")):
            print("     %s" % x)


if __name__ == "__main__":
    evidence_a()
    evidence_b()
    evidence_c()
