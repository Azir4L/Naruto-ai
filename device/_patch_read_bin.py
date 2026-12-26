import io, re, sys, os

p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "nrtread.c")
src = io.open(p, encoding="utf-8", newline="").read()

old_block_start = src.index("/* W 0xADDR,LEN")
old_block_end = src.index("static void serve(int c)")
old = src[old_block_start:old_block_end]

new = '''/* W 0xADDR,LEN  —— 单块 hex dump（调试用） */
static int do_read_block(int c, char *args) {
    unsigned long long a = 0;
    int len = 0;
    if (sscanf(args, "%llx,%d", &a, &len) != 2 || len <= 0 || len > 4096) {
        return reply(c, "ERR args\\n");
    }
    static unsigned char buf[4096];
    if (vm_read(g_pid, a, buf, (size_t)len) != len) return reply(c, "ERR read\\n");
    static char out[16384];
    int off = snprintf(out, sizeof out, "OK ");
    for (int i = 0; i < len && off < (int)sizeof out - 4; i++)
        off += snprintf(out + off, sizeof out - off, "%02x", buf[i]);
    out[off++] = '\\n';
    out[off] = 0;
    return reply(c, out);
}

/* B <addr>,<len> —— 二进制块读：先回 4 字节小端长度，再回原始字节。
 * 每块上限 256 KB。hex 编码的 W 有 2 倍膨胀 + snprintf 开销，
 * 扫大段内存时 B 快一个数量级。 */
#define MAXB (256 * 1024)
static int do_read_bin(int c, char *args) {
    unsigned long long a = 0;
    int len = 0;
    if (sscanf(args, "%llx,%d", &a, &len) != 2 || len <= 0 || len > MAXB) {
        return reply(c, "ERR args\\n");
    }
    static unsigned char buf[MAXB];
    ssize_t got = vm_read(g_pid, a, buf, (size_t)len);
    uint32_t n = got > 0 ? (uint32_t)got : 0;
    unsigned char hdr[4];
    hdr[0] = (unsigned char)(n & 0xFF);
    hdr[1] = (unsigned char)((n >> 8) & 0xFF);
    hdr[2] = (unsigned char)((n >> 16) & 0xFF);
    hdr[3] = (unsigned char)((n >> 24) & 0xFF);
    if (write(c, hdr, 4) != 4) return -1;
    if (n && write(c, buf, n) != (ssize_t)n) return -1;
    return 0;
}

'''

if "do_read_bin" in src:
    print("already patched")
    sys.exit(0)

src = src[:old_block_start] + new + src[old_block_end:]

# 挂上 'B' 命令分支
needle = 'else if (start[0] == \'W\' || start[0] == \'w\') do_read_block(c, args);'
if needle not in src:
    print("NEEDLE NOT FOUND for dispatch")
    print([l for l in src.splitlines() if "do_read_block" in l])
    sys.exit(1)
src = src.replace(needle, needle + '\n            else if (start[0] == \'B\' || start[0] == \'b\') do_read_bin(c, args);')

io.open(p, "w", encoding="utf-8", newline="").write(src)
print("patched", p, len(src), "bytes")
