/*
 * nrtclass.c —— 从 IL2CPP 运行时里建「类名 → Il2CppClass*」表，并枚举某类的全部实例
 *
 * 为什么需要它
 * ------------
 * 之前的路子是在内存里盲扫 10 个连续 float（quat+pos+scale），命中 9.6 万个，
 * 再用位移差分筛 —— 那是在噪声里找信号。正确顺序是：
 *
 *   先建「类型」→ 拿到类型准确的实例清单 → 再做几何/行为判据
 *
 * 关键事实（IL2CPP 通用，不需要反编译 metadata）：
 *   1) 每个托管对象头 8 字节 = Il2CppClass*（后面 8 字节是 monitor）
 *   2) Il2CppClass 里有 name（const char*，UTF-8 明文）和紧随其后的 namespaze
 *      —— 引擎类型名不可能被加密，否则反射/序列化/Inspector 全废
 *   3) 所以：全内存搜 ASCII "Transform\0" → 再搜「谁指向这个字符串」→
 *      命中处就是 &klass->name → klass = 命中地址 - O_name
 *   4) O_name 不用猜：对若干个候选偏移 o，统计「堆里有多少对象的第一指针
 *      等于 H-o」。正确的 o 会让某个值命中几千次（每个 Transform 实例一次），
 *      其它 o 几乎为 0。这一步是纯统计，不依赖任何版本知识。
 *
 * 模式
 * ----
 *   --probe                     打印内存画像（各段用途统计）
 *   --str NAME                  搜 ASCII 字符串，打印命中地址
 *   --class NAME [--top N]      建类表：定位 klass* 并统计实例数
 *   --inst                      按上一步的 klass* 枚举实例，打印 GC 对象地址
 *   --layout NAME               对实例做字段布局自标定（找 m_CachedPtr 等）
 *
 * 依赖：Android，root（读 /proc/<pid>/mem 用 process_vm_readv）
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <stdint.h>
#include <fcntl.h>
#include <unistd.h>
#include <errno.h>
#include <ctype.h>
#include <time.h>
#include <sys/uio.h>
#include <math.h>

#define MAXSEG 24576
#define MAXHIT 4096

typedef struct {
    uint64_t lo, hi, off;
    int is_rw, is_rd, is_exec, is_anon;
    char name[112];
} seg_t;

static seg_t g_seg[MAXSEG];
static int g_nseg = 0;
static int g_scan_all = 0;   /* 1 = 扫描只读段（IL2CPP 元数据在 .data.rel.ro） */
static int g_pid = 0;

static long now_ms(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long)ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

/* ------------------------------------------------------------------ maps */
static int load_maps(int pid)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    char line[600];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAXSEG) {
        uint64_t lo, hi, off;
        char perms[8] = {0};
        char name[112] = {0};
        int n = sscanf(line, "%lx-%lx %7s %lx %*s %*s %111[^\n]",
                       &lo, &hi, perms, &off, name);
        if (n < 4) continue;
        seg_t *s = &g_seg[g_nseg++];
        s->lo = lo; s->hi = hi; s->off = off;
        s->is_rw = (perms[1] == 'w');
        s->is_rd = (perms[0] == 'r');
        s->is_exec = (perms[2] == 'x');
        s->is_anon = (name[0] == 0 || name[0] == '[');
        snprintf(s->name, sizeof(s->name), "%s", (n >= 5) ? name : "");
    }
    fclose(f);
    return g_nseg;
}

/* ------------------------------------------------------------------ 内存读 */
static ssize_t vread(uint64_t addr, void *buf, size_t len)
{
    struct iovec l = { buf, len };
    struct iovec r = { (void *)addr, len };
    return process_vm_readv(g_pid, &l, 1, &r, 1, 0);
}

static int r64(uint64_t a, uint64_t *v) { return vread(a, v, 8) == 8; }
static int r32(uint64_t a, uint32_t *v) { return vread(a, v, 4) == 4; }

static int in_any_seg(uint64_t a)
{
    for (int i = 0; i < g_nseg; i++)
        if (a >= g_seg[i].lo && a + 8 <= g_seg[i].hi) return 1;
    return 0;
}

/* 读一个 C 字符串，验证是不是「可打印 ASCII 且长度合理」 */
static int read_cstr(uint64_t addr, char *out, size_t cap)
{
    if (!cap) return 0;
    if (!in_any_seg(addr)) return 0;
    size_t n = cap - 1;
    if (vread(addr, out, n) <= 0) return 0;
    out[n] = 0;
    size_t L = strlen(out);
    if (L < 1 || L > 64) return 0;
    for (size_t i = 0; i < L; i++)
        if ((unsigned char)out[i] < 0x20 || (unsigned char)out[i] > 0x7e) return 0;
    return 1;
}

/* ------------------------------------------------------------------ 字符串搜索 */
static int find_ascii(const char *needle, uint64_t *out, int cap)
{
    size_t nl = strlen(needle);
    int n = 0;
    const size_t CH = 2u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 64);
    if (!buf) return 0;
    for (int i = 0; i < g_nseg && n < cap; i++) {
        if (!g_seg[i].is_rw) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < cap) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < nl + 1) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            buf[got] = 0;
            for (size_t k = 0; k + nl < (size_t)got; k++) {
                if (buf[k] == (uint8_t)needle[0] &&
                    memcmp(buf + k, needle, nl) == 0 &&
                    buf[k + nl] == 0) {          /* 要求以 \0 结尾 */
                    if (n < cap) out[n++] = p + k;
                    if (n >= cap) break;
                }
            }
            p += want > nl ? want - nl : want;
        }
    }
    free(buf);
    return n;
}

/* ------------------------------------------------------------------ 指针搜索 */
static int find_ptr(uint64_t target, uint64_t *out, int cap)
{
    int n = 0;
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 16);
    if (!buf) return 0;
    for (int i = 0; i < g_nseg && n < cap; i++) {
        if (!g_scan_all && !g_seg[i].is_rw) continue;
        if (g_scan_all && !g_seg[i].is_rd) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < cap) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++) {
                if (w[k] == target) {
                    if (n < cap) out[n++] = p + (uint64_t)k * 8;
                    if (n >= cap) break;
                }
            }
            p += want;
        }
    }
    free(buf);
    return n;
}


/* 一遍扫描，同时对多个 target 做「谁指向它」的匹配。返回总命中数。 */
static int find_ptr_multi(uint64_t *targets, int ntgt,
                          uint64_t *out, int cap, int *out_tgt)
{
    if (!ntgt) return 0;
    /* 目标通常集中在少数几个段，做范围粗筛 */
    uint64_t lo = targets[0], hi = targets[0];
    for (int i = 1; i < ntgt; i++) {
        if (targets[i] < lo) lo = targets[i];
        if (targets[i] > hi) hi = targets[i];
    }
    int n = 0;
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 16);
    if (!buf) return 0;
    for (int i = 0; i < g_nseg && n < cap; i++) {
        if (!g_scan_all && !g_seg[i].is_rw) continue;
        if (g_scan_all && !g_seg[i].is_rd) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < cap) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++) {
                uint64_t x = w[k];
                if (x < lo || x > hi) continue;
                for (int t = 0; t < ntgt; t++) {
                    if (x == targets[t]) {
                        if (n < cap) {
                            out[n] = p + (uint64_t)k * 8;
                            if (out_tgt) out_tgt[n] = t;
                            n++;
                        }
                        break;
                    }
                }
                if (n >= cap) break;
            }
            p += want;
        }
    }
    free(buf);
    return n;
}

/* ------------------------------------------------------------------ 堆候选 */
/* 可作为「GC 堆」的段：匿名 rw、大小 1MB~2GB、不是 [stack]/[heap] */
static int is_heap_seg(const seg_t *s)
{
    uint64_t sz = s->hi - s->lo;
    if (!s->is_rw || !s->is_anon) return 0;
    if (sz < (1u << 20) || sz > (2ull << 30)) return 0;
    if (strstr(s->name, "[stack]") || strstr(s->name, "[heap]")) return 0;
    return 1;
}

static void heap_summary(void)
{
    uint64_t tot = 0;
    int n = 0;
    for (int i = 0; i < g_nseg; i++)
        if (is_heap_seg(&g_seg[i])) { tot += g_seg[i].hi - g_seg[i].lo; n++; }
    printf("  heap segments=%d bytes=%.1f MB\n", n, tot / 1048576.0);
}

/*
 * 统计「堆里每个 8 字节字的值，落在候选集合里」的次数。
 *
 * 候选是若干 klass* 猜测值（H - o）。它们全部位于同一块元数据段附近，
 * 所以先用 min/max range 做粗筛，再逐值比较 —— 这样 1.5GB 的堆
 * 只要一遍扫描就能同时统计全部候选，实测 1~2 秒。
 */
typedef struct { uint64_t v; long cnt; int off_idx; int src; } cand_t;

static void count_candidates(cand_t *cs, int ncs)
{
    if (!ncs) return;
    uint64_t lo = cs[0].v, hi = cs[0].v;
    for (int i = 1; i < ncs; i++) {
        if (cs[i].v < lo) lo = cs[i].v;
        if (cs[i].v > hi) hi = cs[i].v;
    }
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 16);
    if (!buf) return;
    for (int i = 0; i < g_nseg; i++) {
        if (!is_heap_seg(&g_seg[i])) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++) {
                uint64_t x = w[k];
                if (x < lo || x > hi) continue;
                for (int c = 0; c < ncs; c++)
                    if (cs[c].v == x) { cs[c].cnt++; break; }
            }
            p += want;
        }
    }
    free(buf);
}

/* ------------------------------------------------------------------ probe */
static void do_probe(void)
{
    printf("{\"pid\":%d,\"segments\":%d}\n", g_pid, g_nseg);
    uint64_t code = 0, data = 0, anon = 0;
    int ncode = 0, ndata = 0, nanon = 0;
    for (int i = 0; i < g_nseg; i++) {
        uint64_t sz = g_seg[i].hi - g_seg[i].lo;
        if (g_seg[i].is_exec) { code += sz; ncode++; }
        else if (!g_seg[i].is_anon) { data += sz; ndata++; }
        else { anon += sz; nanon++; }
    }
    printf("  exec   %4d segs %8.1f MB\n", ncode, code / 1048576.0);
    printf("  file   %4d segs %8.1f MB\n", ndata, data / 1048576.0);
    printf("  anon   %4d segs %8.1f MB\n", nanon, anon / 1048576.0);
    heap_summary();
}

/* ------------------------------------------------------------------ class */
static uint64_t g_name_str = 0;     /* "Transform\0" 的地址 */
static uint64_t g_klass = 0;        /* 推出来的 Il2CppClass* */
static int g_inst_off = -1;         /* 对象头里 klass 指针的偏移（正常 0） */

static int do_class(const char *name, int top)
{
    long t0 = now_ms();

    /* 步骤 1：找类名字符串 S */
    static uint64_t S[MAXHIT];
    int ns = find_ascii(name, S, MAXHIT);
    printf("[1] \"%s\" 字符串命中 %d 个 (%ld ms)\n", name, ns, now_ms() - t0);
    if (!ns) return 1;

    /* 步骤 2：找「谁指向 S」= &klass->name，记作 H */
    static uint64_t H[MAXHIT * 4];
    static int HT[MAXHIT * 4];
    t0 = now_ms();
    int nh = find_ptr_multi(S, ns, H, MAXHIT * 4, HT);
    printf("[2] 指向类名字符串的指针 %d 个 (%ld ms)\n", nh, now_ms() - t0);
    if (!nh) { printf("  没有任何指针指向它 —— 说明字符串不是 Il2CppClass::name\n"); return 1; }

    /* 步骤 3：过滤 —— H+8 必须是一个合法 C 字符串（namespaze）或 NULL */
    static uint64_t G[MAXHIT * 4];
    static int GT[MAXHIT * 4];
    int ng = 0;
    for (int i = 0; i < nh && ng < MAXHIT * 4; i++) {
        uint64_t ns_ptr = 0;
        char tmp[96];
        if (!r64(H[i] + 8, &ns_ptr)) continue;
        if (ns_ptr == 0) { G[ng] = H[i]; GT[ng] = HT[i]; ng++; continue; }
        if (read_cstr(ns_ptr, tmp, sizeof(tmp))) { G[ng] = H[i]; GT[ng] = HT[i]; ng++; }
    }
    printf("[3] namespaze 合法的 %d 个\n", ng);
    for (int i = 0; i < ng && i < 6; i++) {
        uint64_t nsp = 0;
        char tmp[96] = "(null)";
        r64(G[i] + 8, &nsp);
        if (nsp) read_cstr(nsp, tmp, sizeof(tmp));
        printf("     H=0x%llx ns=\"%s\"\n", (unsigned long long)G[i], tmp);
    }
    /* namespaze 校验在部分版本/混淆下会全灭（字段布局不同）。
     * 回退：不做 namespaze 过滤，把全部 H 交给步骤 4 的引用计数投票 ——
     * 真正的 Il2CppClass 会被堆里数千个对象首指针命中，误报几乎不可能赢。 */
    if (!ng) {
        printf("[3] namespaze 全灭，回退为不过滤（交给引用计数投票）%c", 10);
        for (int i = 0; i < nh && ng < MAXHIT * 4; i++) { G[ng] = H[i]; GT[ng] = HT[i]; ng++; }
        printf("[3b] 回退后候选 H=%d%c", ng, 10);
    }

    /* 步骤 4：klass = H - o，用「堆里有多少对象首指针等于它」投票 */
    static const int OFFS[] = { 0x00, 0x08, 0x10, 0x18, 0x20, 0x28, 0x30, 0x38, 0x40 };
    static const char *ONAME[] = { "0x00","0x08","0x10","0x18","0x20","0x28","0x30","0x38","0x40" };
    int noff = (int)(sizeof(OFFS) / sizeof(OFFS[0]));

    static cand_t cs[MAXHIT * 4 * 9];
    int nc = 0;
    for (int i = 0; i < ng; i++) {
        for (int j = 0; j < noff; j++) {
            uint64_t k = G[i] - OFFS[j];
            if (!in_any_seg(k)) continue;
            int dup = 0;
            for (int m = 0; m < nc; m++) if (cs[m].v == k) { dup = 1; break; }
            if (dup || nc >= MAXHIT * 4 * 9) continue;
            cs[nc].v = k; cs[nc].cnt = 0;
            cs[nc].off_idx = OFFS[j];
            cs[nc].src = i;
            nc++;
        }
    }
    printf("[4] 候选 klass* %d 个，统计堆内引用…\n", nc);
    t0 = now_ms();
    count_candidates(cs, nc);
    printf("[4] 完成 (%ld ms)\n", now_ms() - t0);

    for (int i = 0; i < nc; i++)
        for (int j = i + 1; j < nc; j++)
            if (cs[j].cnt > cs[i].cnt) { cand_t t = cs[i]; cs[i] = cs[j]; cs[j] = t; }

    printf("[4] 引用次数 top %d：\n", top);
    for (int i = 0; i < nc && i < top; i++) {
        if (cs[i].cnt <= 0) break;
        printf("     klass*=0x%llx refs=%ld  (H-0x%02x)\n",
               (unsigned long long)cs[i].v, cs[i].cnt, cs[i].off_idx);
    }
    if (nc && cs[0].cnt > 0) {
        g_klass = cs[0].v;
        printf("[class] SELECT klass*=0x%llx refs=%ld\n",
               (unsigned long long)g_klass, cs[0].cnt);
    } else {
        printf("[class] 没有任何候选被堆引用 —— 这条路走不通\n");
    }
    return 0;
}

/* ------------------------------------------------------------------ inst */
static int do_inst(int limit)
{
    if (!g_klass) { printf("  先跑 --class NAME 得到 klass*\n"); return 1; }
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 16);
    if (!buf) return 1;
    int n = 0;
    printf("[inst] klass=0x%llx\n", (unsigned long long)g_klass);
    for (int i = 0; i < g_nseg && n < limit; i++) {
        if (!is_heap_seg(&g_seg[i])) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < limit) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++) {
                if (w[k] == g_klass) {
                    printf("     obj=0x%llx\n", (unsigned long long)(p + (uint64_t)k * 8));
                    if (++n >= limit) break;
                }
            }
            p += want;
        }
    }
    printf("[inst] total=%d\n", n);
    free(buf);
    return 0;
}


/* ------------------------------------------------------------------ xform */
/*
 * 枚举某 klass 的全部实例 → 读 instance+16（il2cpp 对象头 16 字节后的
 * m_CachedPtr）→ 在 native 结构前 0x200 字节里找 quat+pos 模式。
 *
 * 这样得到的候选**全部是真实 Transform**（类型已确认），数量是 5064，
 * 而不是盲扫出来的 145764。之后无论做位移差分还是方向相关性，
 * 都是在「已知正确的类型」里筛，不是在噪声里捞。
 */
typedef struct { uint64_t inst; uint64_t nat; float pos[3]; float sc[3]; int ok; } xf_t;

static int xform_scan(uint64_t klass, xf_t *out, int cap)
{
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 16);
    if (!buf) return 0;
    int n = 0;
    for (int i = 0; i < g_nseg && n < cap; i++) {
        if (!is_heap_seg(&g_seg[i])) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < cap) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++) {
                if (w[k] != klass) continue;
                uint64_t inst = p + (uint64_t)k * 8;
                uint64_t nat = 0;
                if (!r64(inst + 16, &nat) || nat < 0x1000) continue;
                if (!in_any_seg(nat)) continue;

                /* 在 native 结构前 0x200 字节里找 quat+pos：|
                 * q 的模长 ≈1，紧跟 3 个有限且不过大的 float。*/
                uint8_t raw[0x200];
                /* vread 返回 ssize_t：失败是 -1，赋给 size_t 会变成 SIZE_MAX，
                 * 后面的 nfl 就会暴涨导致越界（这个坑踩过）。必须用 ssize_t。 */
                ssize_t got2 = vread(nat, raw, sizeof(raw));
                if (got2 < (ssize_t)0x40) continue;
                float *f = (float *)raw;
                int found = 0;
                size_t nfl = (size_t)got2 / 4;
                for (size_t o = 0; o + 7 < nfl; o++) {
                    float qx = f[o], qy = f[o+1], qz = f[o+2], qw = f[o+3];
                    float qn = qx*qx + qy*qy + qz*qz + qw*qw;
                    if (qn < 0.96f || qn > 1.04f) continue;
                    if (qx < -1.01f || qx > 1.01f) continue;
                    if (qy < -1.01f || qy > 1.01f) continue;
                    if (qz < -1.01f || qz > 1.01f) continue;
                    if (qw < -1.01f || qw > 1.01f) continue;
                    float px = f[o+4], py = f[o+5], pz = f[o+6];
                    if (px != px || py != py || pz != pz) continue;
                    if (px > 20000 || px < -20000) continue;
                    if (py > 20000 || py < -20000) continue;
                    if (pz > 20000 || pz < -20000) continue;
                    /* localScale 紧跟 position：三分量都 > 0 且 < 1000，
                       且最大/最小比 < 50（角色根节点通常就是 1,1,1）*/
                    if (o + 10 >= nfl) continue;
                    float sx = f[o+7], sy2 = f[o+8], sz = f[o+9];
                    if (sx != sx || sy2 != sy2 || sz != sz) continue;
                    if (sx <= 0 || sy2 <= 0 || sz <= 0) continue;
                    if (sx > 1000 || sy2 > 1000 || sz > 1000) continue;
                    float smin = sx, smax = sx;
                    if (sy2 < smin) smin = sy2; if (sy2 > smax) smax = sy2;
                    if (sz < smin) smin = sz; if (sz > smax) smax = sz;
                    if (smax / smin > 50.0f) continue;
                    if (n >= cap) break;
                    out[n].inst = inst;
                    out[n].nat  = nat;
                    out[n].pos[0] = px; out[n].pos[1] = py; out[n].pos[2] = pz;
                    out[n].sc[0] = sx; out[n].sc[1] = sy2; out[n].sc[2] = sz;
                    out[n].ok = (int)o;
                    n++;
                    found = 1;
                    break;
                }
                (void)found;
                if (n >= cap) break;
            }
            p += want;
        }
    }
    free(buf);
    return n;
}

static int do_xform(const char *klass_hex, int limit)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }

    const int CAP = 60000;
    xf_t *xs = (xf_t *)malloc(sizeof(xf_t) * CAP);
    if (!xs) { printf("oom\n"); return 1; }
    fprintf(stderr, "[xform] klass=0x%llx cap=%d\n", (unsigned long long)klass, CAP);
    long t0 = now_ms();
    int n = xform_scan(klass, xs, CAP);
    fprintf(stderr, "[xform] scan done n=%d\n", n);
    printf("[xform] klass=0x%llx 实例带 pos 的 %d 个 (%ld ms)\n",
           (unsigned long long)klass, n, now_ms() - t0);

    printf("{\"xform\":[");
    for (int i = 0; i < n && i < limit; i++) {
        if (i) printf(",");
        printf("{\"inst\":\"0x%llx\",\"nat\":\"0x%llx\",\"o\":%d,"
               "\"pos\":[%.4f,%.4f,%.4f],\"scale\":[%.3f,%.3f,%.3f]}",
               (unsigned long long)xs[i].inst, (unsigned long long)xs[i].nat,
               xs[i].ok, xs[i].pos[0], xs[i].pos[1], xs[i].pos[2],
               xs[i].sc[0], xs[i].sc[1], xs[i].sc[2]);
    }
    printf("],\"total\":%d}\n", n);
    return 0;
}


/* ------------------------------------------------------------------ diffx */
/*
 * 联合差分：不猜布局，让数据自己说话。
 *
 * 思路：
 *   1) 拿到某 klass 的全部实例（Transform 有 3012 个），每个实例读 native
 *      结构前 WIN 字节（默认 0x800 = 512 个 float）
 *   2) 移动角色
 *   3) 再读一遍，逐 (实例, float 偏移) 求差值
 *   4) 只报「位移落在 [min_d, max_d] 且前后两次都有限」的位置
 *
 * 为什么这样最稳：
 *   - 不需要知道 Transform 里 position 在第几个 float
 *   - 不需要知道 native 结构怎么排
 *   - 角色移动只会让「它的 position」这一处产生 3~30 单位的位移，
 *     而 UI/骨骼/常量表的 float 要么不动，要么跳得毫无规律
 *   - 3012 × 512 = 154 万个 float，一遍扫完不到 1 秒
 */
#define WIN_BYTES 0x800
#define WIN_FLOATS (WIN_BYTES / 4)

static int snap_floats(xf_t *xs, int n, float **out)
{
    float *buf = (float *)malloc(sizeof(float) * (size_t)n * WIN_FLOATS);
    if (!buf) return 0;
    for (int i = 0; i < n; i++) {
        uint8_t raw[WIN_BYTES];
        memset(raw, 0, sizeof(raw));
        ssize_t got = vread(xs[i].nat, raw, sizeof(raw));
        float *dst = buf + (size_t)i * WIN_FLOATS;
        if (got <= 0) {
            for (int k = 0; k < WIN_FLOATS; k++) dst[k] = NAN;
            continue;
        }
        size_t nf = (size_t)got / 4;
        memcpy(dst, raw, nf * 4);
        for (size_t k = nf; k < WIN_FLOATS; k++) dst[k] = NAN;
        /* JSON 不接受 nan/inf —— 统一换成哨兵值 1e9，后面值域判据会自然排除 */
        for (int k = 0; k < WIN_FLOATS; k++) {
            if (dst[k] != dst[k]) dst[k] = 1e9f;
            else if (dst[k] > 1e18f || dst[k] < -1e18f) dst[k] = 1e9f;
            else if (dst[k] == (float)INFINITY || dst[k] == -(float)INFINITY) dst[k] = 1e9f;
        }
    }
    *out = buf;
    return 1;
}

static int do_diffx(const char *klass_hex, float min_d, float max_d, double gap_s, int move_dir)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }

    const int CAP = 60000;
    xf_t *xs = (xf_t *)malloc(sizeof(xf_t) * CAP);
    if (!xs) { printf("oom\n"); return 1; }
    int n = xform_scan(klass, xs, CAP);
    fprintf(stderr, "[diffx] instances=%d\n", n);
    if (!n) { free(xs); return 1; }

    float *A = NULL, *B = NULL;
    if (!snap_floats(xs, n, &A)) { free(xs); return 1; }

    /* 提示外部去移动（本程序不注入输入，保持单一职责） */
    printf("{\"ready\":true,\"instances\":%d,\"gap\":%.2f,\"move\":%d}\n",
           n, gap_s, move_dir);
    fflush(stdout);

    /* 等外部发完移动再继续 —— 用 stdin 读一行作为同步点 */
    char line[64];
    if (!fgets(line, sizeof(line), stdin)) { /* 没有 stdin 就按 gap 等 */
        struct timespec ts = { (time_t)gap_s, (long)((gap_s - (long)gap_s) * 1e9) };
        nanosleep(&ts, NULL);
    }

    if (!snap_floats(xs, n, &B)) { free(A); free(xs); return 1; }

    printf("{\"moved\":[");
    int shown = 0;
    for (int i = 0; i < n; i++) {
        float *a = A + (size_t)i * WIN_FLOATS;
        float *b = B + (size_t)i * WIN_FLOATS;
        for (int k = 0; k + 2 < WIN_FLOATS; k++) {
            float ax = a[k], ay = a[k+1], az = a[k+2];
            if (ax != ax || ay != ay || az != az) continue;
            float bx = b[k], by = b[k+1], bz = b[k+2];
            if (bx != bx || by != by || bz != bz) continue;
            float dx = bx - ax, dy = by - ay, dz = bz - az;
            float d = sqrtf(dx*dx + dy*dy + dz*dz);
            if (d < min_d || d > max_d) continue;
            /* 三个分量都必须是「有限的普通数」—— 排除 1e19 那种垃圾 */
            if (fabsf(ax) > 20000 || fabsf(ay) > 20000 || fabsf(az) > 20000) continue;
            if (fabsf(bx) > 20000 || fabsf(by) > 20000 || fabsf(bz) > 20000) continue;
            if (shown) printf(",");
            printf("{\"inst\":\"0x%llx\",\"nat\":\"0x%llx\",\"f\":%d,"
                   "\"a\":[%.4f,%.4f,%.4f],\"b\":[%.4f,%.4f,%.4f],\"d\":%.4f}",
                   (unsigned long long)xs[i].inst, (unsigned long long)xs[i].nat,
                   k, ax, ay, az, bx, by, bz, d);
            shown++;
            if (shown >= 400) goto done;
        }
    }
done:
    printf("],\"hits\":%d,\"instances\":%d}\n", shown, n);
    free(A); free(B); free(xs);
    return 0;
}


/* ------------------------------------------------------------------ diffx3 */
/*
 * 三快照协议 —— 这是目前最强的判据。
 *
 * 问题：单次「移动前/后」差分，动画、计时器、滑动窗口都会产生位移，
 *       而且窗口滑动让同一个 float 在 k-2..k 三个位置都报出来。
 *
 * 三快照解法：
 *   A  (静止)  snap1
 *   B  (静止)  2 秒后再读一次       —— 真位置必须 a==b（严格不变）
 *   C  (移动后) 注入摇杆再读         —— 真位置必须 |c-b| 落在 [min_d,max_d]
 *
 * 静止期动画在播、计时器在走，所以 |B-A| 不为 0 的全部出局。
 * 这一步的杀伤力极大：实测能把几千个候选压到个位数。
 *
 * 另外用「边界锁定」消除滑动窗口重复：
 *   真 position 是连续的 3 个 float，其前一个（quat 的 w）和后一个（scale.x）
 *   应当基本不变。要求 |Δ(k-1)| 和 |Δ(k+3)| 都很小，就锁定了三元组的起点。
 */
static int do_diffx3(const char *klass_hex, float min_d, float max_d,
                     double idle_s, double gap_s, int move_dir)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }

    const int CAP = 60000;
    xf_t *xs = (xf_t *)malloc(sizeof(xf_t) * CAP);
    if (!xs) { printf("oom\n"); return 1; }
    int n = xform_scan(klass, xs, CAP);
    fprintf(stderr, "[diffx3] instances=%d\n", n);
    if (!n) { free(xs); return 1; }

    float *A = NULL, *B = NULL, *C = NULL;
    if (!snap_floats(xs, n, &A)) { free(xs); return 1; }

    printf("{\"phase\":\"A\",\"instances\":%d}\n", n);
    fflush(stdout);

    /* 静止窗口 */
    struct timespec ts;
    ts.tv_sec = (time_t)idle_s;
    ts.tv_nsec = (long)((idle_s - (double)ts.tv_sec) * 1e9);
    nanosleep(&ts, NULL);

    if (!snap_floats(xs, n, &B)) { free(A); free(xs); return 1; }
    printf("{\"phase\":\"B\"}\n");
    fflush(stdout);

    /* 外部在这之后注入移动；等 gap_s */
    ts.tv_sec = (time_t)gap_s;
    ts.tv_nsec = (long)((gap_s - (double)ts.tv_sec) * 1e9);
    nanosleep(&ts, NULL);

    if (!snap_floats(xs, n, &C)) { free(A); free(B); free(xs); return 1; }

    int shown = 0, still_cnt = 0;
    printf("{\"moved\":[");
    for (int i = 0; i < n; i++) {
        float *a = A + (size_t)i * WIN_FLOATS;
        float *b = B + (size_t)i * WIN_FLOATS;
        float *c = C + (size_t)i * WIN_FLOATS;
        for (int k = 1; k + 4 < WIN_FLOATS; k++) {
            /* 静止期严格不变 */
            float dab = fabsf(b[k] - a[k]) + fabsf(b[k+1] - a[k+1]) + fabsf(b[k+2] - a[k+2]);
            if (dab > 0.01f) continue;
            still_cnt++;

            /* 移动期必须有位移 */
            float dx = c[k] - b[k], dy = c[k+1] - b[k+1], dz = c[k+2] - b[k+2];
            float d = sqrtf(dx*dx + dy*dy + dz*dz);
            if (d < min_d || d > max_d) continue;

            /* 边界锁定：前一个 quat.w 与后一个 scale.x 应当基本不变 */
            if (fabsf(b[k-1] - a[k-1]) > 0.02f) continue;
            if (fabsf(c[k-1] - b[k-1]) > 0.30f) continue;
            if (fabsf(b[k+3] - a[k+3]) > 0.02f) continue;
            if (fabsf(c[k+3] - b[k+3]) > 0.30f) continue;

            /* 值必须合理 */
            if (fabsf(b[k]) > 20000 || fabsf(b[k+1]) > 20000 || fabsf(b[k+2]) > 20000) continue;
            if (fabsf(c[k]) > 20000 || fabsf(c[k+1]) > 20000 || fabsf(c[k+2]) > 20000) continue;

            if (shown) printf(",");
            printf("{\"inst\":\"0x%llx\",\"nat\":\"0x%llx\",\"f\":%d,"
                   "\"b\":[%.4f,%.4f,%.4f],\"c\":[%.4f,%.4f,%.4f],\"d\":%.4f}",
                   (unsigned long long)xs[i].inst, (unsigned long long)xs[i].nat,
                   k, b[k], b[k+1], b[k+2], c[k], c[k+1], c[k+2], d);
            shown++;
            if (shown >= 300) goto done;
        }
    }
done:
    printf("],\"hits\":%d,\"still_checked\":%d,\"instances\":%d}\n",
           shown, still_cnt, n);
    free(A); free(B); free(C); free(xs);
    return 0;
}


/* ------------------------------------------------------------------ dump */
/*
 * 按 klass 枚举实例，把指定 float 偏移处的 3 连值打出来（JSON 行）。
 *
 * 为什么不把快照和移动都塞进 C：
 *   C 里等「外部什么时候移动」只能靠 sleep 猜，很容易错位（已经踩过：
 *   快照 B 在移动之前就拍完了，diff 全 0）。交给 PC 侧控制时序最稳：
 *
 *       dump1 → (PC 注入移动) → dump2 → 比较
 *
 * 一次 dump 654 个实例只要 ~550ms，完全够在 2 秒内做两轮。
 */
static int do_dump(const char *klass_hex, const char *offs_csv)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }

    int offs[64];
    int noff = 0;
    {
        char *tmp = strdup(offs_csv ? offs_csv : "123,176,212");
        char *tok, *save = NULL;
        for (tok = strtok_r(tmp, ",", &save); tok && noff < 64;
             tok = strtok_r(NULL, ",", &save))
            offs[noff++] = atoi(tok);
        free(tmp);
    }
    if (!noff) return 1;

    const int CAP = 60000;
    xf_t *xs = (xf_t *)malloc(sizeof(xf_t) * CAP);
    if (!xs) { printf("oom\n"); return 1; }
    int n = xform_scan(klass, xs, CAP);
    fprintf(stderr, "[dump] instances=%d noff=%d\n", n, noff);

    long t0 = now_ms();
    printf("{\"t\":%ld,\"n\":%d,\"rows\":[", t0, n);
    int shown = 0;
    for (int i = 0; i < n; i++) {
        uint8_t raw[WIN_BYTES];
        ssize_t got = vread(xs[i].nat, raw, sizeof(raw));
        if (got < (ssize_t)((offs[noff-1] + 3) * 4)) continue;
        float *f = (float *)raw;
        if (shown) printf(",");
        printf("{\"i\":\"0x%llx\",\"nat\":\"0x%llx\",\"v\":[",
               (unsigned long long)xs[i].inst, (unsigned long long)xs[i].nat);
        for (int k = 0; k < noff; k++) {
            int o = offs[k];
            if (k) printf(",");
            float a0 = f[o], a1 = f[o+1], a2 = f[o+2];
            if (a0 != a0 || a0 > 1e18f || a0 < -1e18f) a0 = 1e9f;
            if (a1 != a1 || a1 > 1e18f || a1 < -1e18f) a1 = 1e9f;
            if (a2 != a2 || a2 > 1e18f || a2 < -1e18f) a2 = 1e9f;
            printf("[%.5f,%.5f,%.5f]", a0, a1, a2);
        }
        printf("]}");
        shown++;
    }
    printf("],\"shown\":%d}\n", shown);
    free(xs);
    return 0;
}


/* ------------------------------------------------------------------ dumpr */
/*
 * 二进制全量 dump：把每个实例 native 结构前 512 个 float 原样写出。
 *
 * 为什么不用 JSON：617 个实例 × 512 float × 3 字节文本 ≈ 10 MB，adb 传输
 * 和 json.loads 都要好几秒，做不了「1 秒内两次快照」。
 * 二进制是 617 × (8 + 2048) ≈ 1.27 MB，一次 pread 级别就能完成。
 *
 * 格式：
 *   u32 magic 0x4E525444 ("NRTD")
 *   u32 count
 *   per instance: u64 nat, 512 × f32
 */
static int do_dumpr(const char *klass_hex, const char *path)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }
    if (!path) { printf("need --out FILE\n"); return 1; }

    const int CAP = 60000;
    xf_t *xs = (xf_t *)malloc(sizeof(xf_t) * CAP);
    if (!xs) { printf("oom\n"); return 1; }
    int n = xform_scan(klass, xs, CAP);
    if (!n) { free(xs); printf("no instances\n"); return 1; }

    FILE *fp = fopen(path, "wb");
    if (!fp) { free(xs); printf("open %s failed\n", path); return 1; }
    uint32_t magic = 0x4E525444u, cnt = (uint32_t)n;
    fwrite(&magic, 4, 1, fp);
    fwrite(&cnt, 4, 1, fp);

    uint8_t raw[WIN_BYTES];
    for (int i = 0; i < n; i++) {
        uint64_t nat = xs[i].nat;
        fwrite(&nat, 8, 1, fp);
        memset(raw, 0, sizeof(raw));
        ssize_t got = vread(nat, raw, sizeof(raw));
        if (got < 0) got = 0;
        if ((size_t)got < sizeof(raw)) memset(raw + got, 0, sizeof(raw) - (size_t)got);
        float *f = (float *)raw;
        for (int k = 0; k < WIN_FLOATS; k++) {
            float v = f[k];
            if (v != v || v > 1e18f || v < -1e18f) v = 1e9f;   /* NaN/Inf 归一 */
            f[k] = v;
        }
        fwrite(raw, WIN_BYTES, 1, fp);
    }
    fclose(fp);
    free(xs);
    printf("{\"dumped\":%d,\"file\":\"%s\",\"bytes\":%u}\n",
           n, path, (unsigned)(8u + (uint32_t)n * (8u + WIN_BYTES)));
    return 0;
}


/* ------------------------------------------------------------------ ptr */
/*
 * 自解 m_CachedPtr 偏移 —— 这是整条链上最关键的一步。
 *
 * 事实：il2cpp 托管对象头 16 字节（+0 = Il2CppClass*, +8 = monitor），
 *       之后才是字段。UnityEngine.Object 的第一个字段就是 m_CachedPtr
 *       （指向原生对象），所以它通常在 +16 或 +24。
 *
 * 但我不能假设，必须让数据说话：
 *   对每个候选偏移 o，读 inst+o 得到 p，判断 p 是否
 *     (a) 落在某个可读段里
 *     (b) 那块内存的头部看着像 Unity 原生对象（有非零的 vtable/klass 指针）
 *   统计「(a) 命中率」。
 *
 * 正确偏移的特征：几乎 100% 命中（每个有效 Transform 都有 m_CachedPtr），
 * 而其它偏移的命中率会明显低（可能是 0，或少量巧合）。
 *
 * 之前的 bug：直接假设 inst+16 就是 m_CachedPtr，读出来一半是垃圾，
 * 导致后面所有 snapshot / diff 全在垃圾上做。
 */
static int do_ptr(const char *klass_hex, int limit)
{
    uint64_t klass = klass_hex ? (uint64_t)strtoull(klass_hex, NULL, 0) : 0;
    if (!klass) klass = g_klass;
    if (!klass) { printf("need --klass 0x...\n"); return 1; }

    /* 偏移范围放宽到 0x10..0x100 —— Il2CppClass 头部大小随版本变化，
     * m_CachedPtr 不一定在 +16。 */
    enum { NC = 31 };
    int cand[NC];
    for (int i = 0; i < NC; i++) cand[i] = 0x10 + i * 8;
    long ok[NC], tot = 0;
    for (int i = 0; i < NC; i++) ok[i] = 0;

    const int CAP = 80000;
    uint64_t *insts = (uint64_t *)malloc(sizeof(uint64_t) * CAP);
    if (!insts) return 1;
    int n = 0;
    const size_t CH = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CH + 64);
    if (!buf) { free(insts); return 1; }
    for (int i = 0; i < g_nseg && n < CAP; i++) {
        if (!is_heap_seg(&g_seg[i])) continue;
        uint64_t p = g_seg[i].lo;
        while (p < g_seg[i].hi && n < CAP) {
            size_t want = CH;
            if (p + want > g_seg[i].hi) want = (size_t)(g_seg[i].hi - p);
            if (want < 16) break;
            ssize_t got = vread(p, buf, want);
            if (got <= 0) { p += want; continue; }
            int m = (int)(got / 8);
            uint64_t *w = (uint64_t *)buf;
            for (int k = 0; k < m; k++)
                if (w[k] == klass && n < CAP) insts[n++] = p + (uint64_t)k * 8;
            p += want;
        }
    }
    fprintf(stderr, "[ptr] instances=%d\n", n);

    /* 判据：inst+o 读到的 p 必须
     *   (a) 16 字节对齐（Unity 原生对象按 16 对齐）
     *   (b) 落在某个可读段内
     *   (c) 该段内 p 处至少能读出 64 字节且不全为 0
     * 不要求 p 的头 8 字节是合法指针 —— Unity 原生 Object 头部是 MemLabelId，不是指针。 */
    char probe[64];
    for (int i = 0; i < n; i++) {
        tot++;
        for (int c = 0; c < NC; c++) {
            uint64_t p = 0;
            if (!r64(insts[i] + cand[c], &p)) continue;
            if (p < 0x10000) continue;
            if (p & 0xF) continue;
            if (!in_any_seg(p)) continue;
            ssize_t g = vread(p, probe, sizeof(probe));
            if (g < 32) continue;
            int nz = 0;
            for (int z = 0; z < 32; z++) if (probe[z]) nz++;
            if (nz < 4) continue;
            ok[c]++;
        }
    }

    printf("{\"total\":%ld,\"offsets\":[", tot);
    for (int c = 0; c < NC; c++)
        printf("%s{\"off\":%d,\"hit\":%ld,\"rate\":%.3f}",
               c ? "," : "", cand[c], ok[c], tot ? (double)ok[c] / tot : 0.0);
    printf("]}\n");
    (void)limit;
    free(insts); free(buf);
    return 0;
}

/* ------------------------------------------------------------------ main */
int main(int argc, char **argv)
{
    const char *mode = "probe";
    const char *name = "Transform";
    int top = 12, limit = 200;
    float min_d = 2.0f, max_d = 40.0f;
    double gap_s = 1.5;
    double idle_s = 2.0;
    int move_dir = 2;
    const char *offs_csv = "123,176,212";
    const char *out_path = NULL;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) g_pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--probe")) mode = "probe";
        else if (!strcmp(argv[i], "--class")) { mode = "class"; if (i + 1 < argc) name = argv[++i]; }
        else if (!strcmp(argv[i], "--str")) { mode = "str"; if (i + 1 < argc) name = argv[++i]; }
        else if (!strcmp(argv[i], "--inst")) mode = "inst";
        else if (!strcmp(argv[i], "--xform")) mode = "xform";
        else if (!strcmp(argv[i], "--diffx")) mode = "diffx";
        else if (!strcmp(argv[i], "--diffx3")) mode = "diffx3";
        else if (!strcmp(argv[i], "--dump")) mode = "dump";
        else if (!strcmp(argv[i], "--dumpr")) mode = "dumpr";
        else if (!strcmp(argv[i], "--ptr")) mode = "ptr";
        else if (!strcmp(argv[i], "--refs")) { mode = "refs"; g_scan_all = 1; if (i + 1 < argc) name = argv[++i]; }
        else if (!strcmp(argv[i], "--scan-all")) g_scan_all = 1;
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_path = argv[++i];
        else if (!strcmp(argv[i], "--offs") && i + 1 < argc) offs_csv = argv[++i];
        else if (!strcmp(argv[i], "--idle") && i + 1 < argc) idle_s = atof(argv[++i]);
        else if (!strcmp(argv[i], "--min-d") && i + 1 < argc) min_d = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--max-d") && i + 1 < argc) max_d = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--gap") && i + 1 < argc) gap_s = atof(argv[++i]);
        else if (!strcmp(argv[i], "--dir") && i + 1 < argc) move_dir = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--klass") && i + 1 < argc) g_klass = (uint64_t)strtoull(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--top") && i + 1 < argc) top = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--limit") && i + 1 < argc) limit = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--help")) {
            printf("usage: nrtclass --pid N [--probe|--str NAME|--class NAME --top N|--inst --limit N]\n");
            return 0;
        }
    }
    if (g_pid <= 0) { fprintf(stderr, "need --pid\n"); return 2; }

    setvbuf(stdout, NULL, _IOLBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    long t0 = now_ms();
    if (load_maps(g_pid) < 0) { fprintf(stderr, "load_maps failed\n"); return 3; }
    printf("[maps] %d segments (%ld ms)\n", g_nseg, now_ms() - t0);

    if (!strcmp(mode, "probe")) { do_probe(); return 0; }
    if (!strcmp(mode, "str")) {
        uint64_t h[MAXHIT];
        int n = find_ascii(name, h, MAXHIT);
        printf("{\"str\":\"%s\",\"hits\":%d}\n", name, n);
        for (int i = 0; i < n && i < 40; i++) printf("  0x%llx\n", (unsigned long long)h[i]);
        return 0;
    }
    if (!strcmp(mode, "class")) { int rc = do_class(name, top); if (rc) return rc; return do_inst(limit) ? 0 : 0; }
    if (!strcmp(mode, "refs")) {
        /* 字段名不是 klass->name，所以 do_class 的 namespaze 过滤会全灭。
           这里直接找「谁指向这个字符串」，不做任何过滤，把命中逐条打出来，
           并在命中地址周围 ±0x40 打 hexdump —— FieldInfo 的布局是
           { const char* name; const Il2CppType* type; int32 offset; ... }，
           offset 就在 name 指针后面不远处。 */
        uint64_t S[MAXHIT];
        int ns = find_ascii(name, S, MAXHIT);
        printf("[1] \"%s\" hits %d\n", name, ns);
        if (!ns) return 0;
        static uint64_t H[MAXHIT * 8];
        int nh = find_ptr_multi(S, ns, H, MAXHIT * 8, NULL);
        printf("[2] pointers to it: %d\n", nh);
        for (int i = 0; i < nh && i < 24; i++) {
            uint64_t a = H[i];
            uint64_t w[7];
            memset(w, 0, sizeof(w));
            ssize_t got = vread(a, w, 56);
            printf("  ref 0x%llx got=%d :", (unsigned long long)a, (int)got);
            if (got <= 0) { printf(" read-fail"); printf("%c", 10); continue; }
            for (int k = 0; k < 7; k++) printf(" [%d]=0x%llx", k, (unsigned long long)w[k]);
            printf("%c", 10);
        }
        return 0;
    }
    if (!strcmp(mode, "inst")) return do_inst(limit);
    if (!strcmp(mode, "xform")) return do_xform(NULL, limit);
    if (!strcmp(mode, "diffx")) return do_diffx(NULL, min_d, max_d, gap_s, move_dir);
    if (!strcmp(mode, "diffx3")) return do_diffx3(NULL, min_d, max_d, idle_s, gap_s, move_dir);
    if (!strcmp(mode, "dump")) return do_dump(NULL, offs_csv);
    if (!strcmp(mode, "dumpr")) return do_dumpr(NULL, out_path);
    if (!strcmp(mode, "ptr")) return do_ptr(NULL, limit);
    return 0;
}
