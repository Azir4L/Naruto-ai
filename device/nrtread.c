/*
 * nrtread — 常驻内存读取服务（TCP 行协议，每次读 1~3 ms）
 *
 * 为什么需要它：
 *   `nrthunt --watch --rounds 1` 每次要 fork + adb shell + su -c，往返 ~400 ms，
 *   状态读取被卡在 2.4 Hz，连 15fps 的决策都喂不满。改成常驻连接后实测
 *   单次读取 ~1 ms，30 Hz 以上完全够用。
 *
 * 协议（一行一条，空格分隔；回复也是一行）：
 *   R <addr>[,<addr>...]        按 int32 读，返回 "OK <hex>,<hex>..."（0x 前缀，超出按原样）
 *   F <addr>[,<addr>...]        按 float32 读，返回 "OK <f>,<f>..."
 *   W <addr>,<len> <addr>,<len> 按块读，返回 "OK <hexbytes>"（小端 hex）
 *   P                           返回当前 pid
 *   Q                           退出
 *
 * 用法：
 *   nrtread --tcp 9703 --pid 9837
 *   （或 --name com.tencent.KiHan 由程序自己找 pid）
 *
 * 编译：见 build.sh（自动编入 BINS）
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/uio.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

#define MAXA 512

static int g_pid = 0;

static ssize_t vm_read(int pid, unsigned long long addr, void *buf, size_t n) {
    struct iovec local = {buf, n};
    struct iovec remote = {(void *)(uintptr_t)addr, n};
    return process_vm_readv(pid, &local, 1, &remote, 1, 0);
}

static int find_pid_by_name(const char *name) {
    char path[128], buf[4096];
    snprintf(path, sizeof path, "/proc");
    /* 简易实现：扫 /proc/<pid>/cmdline */
    FILE *fp = popen("pidof com.tencent.KiHan", "r");
    if (!fp) return 0;
    int p = 0;
    if (fscanf(fp, "%d", &p) != 1) p = 0;
    pclose(fp);
    (void)buf;
    return p;
}

static int reply(int c, const char *s) {
    size_t n = strlen(s);
    return write(c, s, n) == (ssize_t)n ? 0 : -1;
}

static int do_read_int(int c, char *args) {
    static char out[8192];
    size_t off = 0;
    int n = 0;
    out[off++] = 'O';
    out[off++] = 'K';
    out[off++] = ' ';
    for (char *p = strtok(args, ","); p && n < MAXA; p = strtok(NULL, ","), n++) {
        unsigned long long a = strtoull(p, NULL, 0);
        int32_t v = 0;
        if (vm_read(g_pid, a, &v, 4) != 4) v = 0x7BADBAD;
        int k = snprintf(out + off, sizeof out - off - 2, n ? ",0x%X" : "0x%X", (uint32_t)v);
        if (k <= 0) break;
        off += (size_t)k;
        if (off > sizeof out - 32) break;
    }
    out[off++] = '\n';
    out[off] = 0;
    return reply(c, out);
}

static int do_read_float(int c, char *args) {
    static char out[8192];
    size_t off = 0;
    int n = 0;
    out[off++] = 'O'; out[off++] = 'K'; out[off++] = ' ';
    for (char *p = strtok(args, ","); p && n < MAXA; p = strtok(NULL, ","), n++) {
        unsigned long long a = strtoull(p, NULL, 0);
        float v = 0.0f;
        if (vm_read(g_pid, a, &v, 4) != 4) v = -12345.0f;
        int k = snprintf(out + off, sizeof out - off - 2, n ? ",%.6f" : "%.6f", (double)v);
        if (k <= 0) break;
        off += (size_t)k;
        if (off > sizeof out - 32) break;
    }
    out[off++] = '\n';
    out[off] = 0;
    return reply(c, out);
}

/* W 0xADDR,LEN  —— 单块 hex dump（调试用） */
static int do_read_block(int c, char *args) {
    unsigned long long a = 0;
    int len = 0;
    if (sscanf(args, "%llx,%d", &a, &len) != 2 || len <= 0 || len > 4096) {
        return reply(c, "ERR args\n");
    }
    static unsigned char buf[4096];
    if (vm_read(g_pid, a, buf, (size_t)len) != len) return reply(c, "ERR read\n");
    static char out[16384];
    int off = snprintf(out, sizeof out, "OK ");
    for (int i = 0; i < len && off < (int)sizeof out - 4; i++)
        off += snprintf(out + off, sizeof out - off, "%02x", buf[i]);
    out[off++] = '\n';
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
        return reply(c, "ERR args\n");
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

static void serve(int c) {
    char buf[65536];
    size_t used = 0;
    for (;;) {
        ssize_t got = read(c, buf + used, sizeof buf - used - 1);
        if (got <= 0) return;
        used += (size_t)got;
        buf[used] = 0;
        char *start = buf;
        for (;;) {
            char *nl = strchr(start, '\n');
            if (!nl) break;
            *nl = 0;
            char *sp = strchr(start, ' ');
            char *args = sp ? sp + 1 : (char *)"";
            if (sp) *sp = 0;
            if (start[0] == 'Q' || start[0] == 'q') { reply(c, "BYE\n"); return; }
            else if (start[0] == 'P' || start[0] == 'p') {
                char o[64];
                snprintf(o, sizeof o, "OK %d\n", g_pid);
                reply(c, o);
            }
            else if (start[0] == 'R' || start[0] == 'r') do_read_int(c, args);
            else if (start[0] == 'F' || start[0] == 'f') do_read_float(c, args);
            else if (start[0] == 'W' || start[0] == 'w') do_read_block(c, args);
            else if (start[0] == 'B' || start[0] == 'b') do_read_bin(c, args);
            else if (start[0] == 'S' || start[0] == 's') {   /* S <pid> 换目标进程 */
                g_pid = atoi(args);
                char o[64];
                snprintf(o, sizeof o, "OK %d\n", g_pid);
                reply(c, o);
            }
            else reply(c, "ERR cmd\n");
            start = nl + 1;
        }
        used = strlen(start);
        memmove(buf, start, used + 1);
        if (used > sizeof buf - 2) return;
    }
}

int main(int argc, char **argv) {
    int port = 9703;
    const char *name = "com.tencent.KiHan";
    signal(SIGPIPE, SIG_IGN);
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--tcp") && i + 1 < argc) port = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--pid") && i + 1 < argc) g_pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--name") && i + 1 < argc) name = argv[++i];
    }
    if (!g_pid) g_pid = find_pid_by_name(name);
    if (!g_pid) { fprintf(stderr, "no pid\n"); return 2; }

    int ls = socket(AF_INET, SOCK_STREAM, 0);
    int one = 1;
    setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &one, sizeof one);
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof sa);
    sa.sin_family = AF_INET;
    sa.sin_port = htons((uint16_t)port);
    sa.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(ls, (struct sockaddr *)&sa, sizeof sa) < 0) { perror("bind"); return 3; }
    if (listen(ls, 8) < 0) { perror("listen"); return 3; }
    fprintf(stderr, "[nrtread] pid=%d listening on tcp %d\n", g_pid, port);
    for (;;) {
        int c = accept(ls, NULL, NULL);
        if (c < 0) continue;
        serve(c);
        close(c);
    }
}
