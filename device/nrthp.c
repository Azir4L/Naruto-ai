/*
 * nrthp.c -- 用「数值时序」在游戏内存里定位血量/能量（不做全量盲扫）
 *
 * 为什么不用视觉：HUD 血条只能给出粗略比例，特效一盖就断，而且换角色/换模式
 * 取样区全变。真正的数值只存在进程内存里。
 *
 * 做法（三步筛，每一步都砍掉一个数量级）：
 *   1) 静默扫描：在 rw 段里找 float ∈ [lo,hi]
 *   2) 稳定筛选：等 stable_ms 再读一遍，只留「值没变」的地址
 *      —— 血条、能量条在不受击时是恒定的，动画计时器不是
 *   3) 事件筛选：触发一次受击/放技能，再读一遍，只留「按预期方向变了」的地址
 *
 * 用法：
 *   nrthp --pid N --probe
 *   nrthp --pid N --find 0.15,0.30 --stable-ms 2500 --limit 60
 *   nrthp --pid N --watch 0x7f...,0x7f... --rounds 8 --interval 500
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/uio.h>

#include "common/nrt.h"

#define PAGE_SZ 4096
#define MAX_SEGS 24576
#define MAX_CAND 4000000

typedef struct { uint64_t lo, hi; char name[64]; } seg_t;
typedef struct { uint64_t addr; float v; } cand_t;

static seg_t g_segs[MAX_SEGS];
static int    g_nseg = 0;
static cand_t *g_c = NULL;
static long   g_nc = 0;

static double now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec * 1000.0 + ts.tv_nsec / 1e6;
}

static ssize_t vm_read(int pid, uint64_t addr, void *buf, size_t n) {
    struct iovec local = { buf, n };
    struct iovec remote = { (void *)(uintptr_t)addr, n };
    return process_vm_readv(pid, &local, 1, &remote, 1, 0);
}

static int name_skip(const char *name) {
    static const char *bad[] = {
        "dalvik", "boot", "[stack]", "[heap]", "libc_malloc",
        "gralloc", "EGL", "GL", "audio", "media", "vvar", "vdso",
        "vsyscall", "jit", "profiler", "kgsl", "gpu", ".apk", "/oat/",
        "/art/", "/dev/", "scudo", NULL
    };
    for (int i = 0; bad[i]; i++)
        if (strstr(name, bad[i])) return 1;
    return 0;
}

static int load_maps(int pid, int game_only) {
    char path[128];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) { NRT_LOGE("open %s: %s", path, strerror(errno)); return -1; }
    char line[512];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAX_SEGS) {
        uint64_t lo, hi;
        char perms[8] = {0}, name[64] = {0};
        int nf = sscanf(line, "%lx-%lx %7s %*s %*s %*s %63[^\n]", &lo, &hi, perms, name);
        if (nf < 3) continue;
        if (perms[0] != 'r' || perms[1] != 'w') continue;
        char *p = name;
        while (*p == ' ') p++;
        if (game_only) {
            if (name_skip(p)) continue;
            uint64_t sz = hi - lo;
            int is_game_lib = strstr(p, "libil2cpp") || strstr(p, "libunity") ||
                              strstr(p, "libmain") || strstr(p, "libxlua") ||
                              strstr(p, "lib_burst") || strstr(p, "libunityPlugin");
            int anon_ok = (p[0] == 0 || !strncmp(p, "[anon", 5)) &&
                          sz >= 65536 && sz <= (256ull << 20);
            if (!is_game_lib && !anon_ok) continue;
        }
        g_segs[g_nseg].lo = lo;
        g_segs[g_nseg].hi = hi;
        snprintf(g_segs[g_nseg].name, sizeof(g_segs[g_nseg].name), "%s",
                 p[0] ? p : "[anon]");
        g_nseg++;
    }
    fclose(f);
    return 0;
}

static uint64_t total_bytes(void) {
    uint64_t t = 0;
    for (int i = 0; i < g_nseg; i++) t += g_segs[i].hi - g_segs[i].lo;
    return t;
}

static long scan_page(const uint8_t *buf, size_t n, uint64_t base,
                      float lo, float hi, cand_t *out, long cap) {
    long k = 0;
    for (size_t o = 0; o + 4 <= n; o += 4) {
        float v;
        memcpy(&v, buf + o, 4);
        if (!(v >= lo && v <= hi)) continue;
        if (k >= cap) return k;
        out[k].addr = base + o;
        out[k].v = v;
        k++;
    }
    return k;
}

static long scan_all(int pid, float lo, float hi) {
    uint8_t *buf = malloc(PAGE_SZ);
    long capleft = MAX_CAND;
    g_nc = 0;
    double t0 = now_ms();
    for (int s = 0; s < g_nseg && capleft > 0; s++) {
        for (uint64_t a = g_segs[s].lo; a < g_segs[s].hi && capleft > 0; a += PAGE_SZ) {
            size_t want = PAGE_SZ;
            if (a + want > g_segs[s].hi) want = g_segs[s].hi - a;
            ssize_t got = vm_read(pid, a, buf, want);
            if (got <= 0) continue;
            long k = scan_page(buf, (size_t)got, a, lo, hi, g_c + g_nc, capleft);
            g_nc += k;
            capleft -= k;
        }
    }
    free(buf);
    NRT_LOGI("[scan] float in [%.3f,%.3f] -> %ld candidates in %.0f ms",
             lo, hi, g_nc, now_ms() - t0);
    return g_nc;
}

static long refine_stable(int pid, float lo, float hi, float tol) {
    long keep = 0;
    uint8_t *buf = malloc(PAGE_SZ);
    for (long i = 0; i < g_nc; i++) {
        uint64_t page = g_c[i].addr & ~(uint64_t)(PAGE_SZ - 1);
        size_t off = (size_t)(g_c[i].addr - page);
        ssize_t got = vm_read(pid, page, buf, PAGE_SZ);
        if (got <= (ssize_t)(off + 4)) continue;
        float v;
        memcpy(&v, buf + off, 4);
        if (!(v >= lo && v <= hi)) continue;
        float d = v - g_c[i].v;
        if (d < 0) d = -d;
        if (d > tol) continue;
        g_c[keep] = g_c[i];
        g_c[keep].v = v;
        keep++;
    }
    free(buf);
    long dropped = g_nc - keep;
    g_nc = keep;
    NRT_LOGI("[stable] kept %ld (dropped %ld)", keep, dropped);
    return keep;
}

static int do_watch(int pid, const char *list, int rounds, int interval_ms) {
    uint64_t addrs[64];
    int n = 0;
    const char *p = list;
    while (*p && n < 64) {
        char *end = NULL;
        uint64_t a = strtoull(p, &end, 16);
        if (end == p) break;
        addrs[n++] = a;
        p = end;
        while (*p == ',' || *p == ' ') p++;
    }
    if (n == 0) { NRT_LOGE("no addresses"); return 2; }
    for (int r = 0; r < rounds; r++) {
        double t = now_ms();
        printf("{\"t\":%.0f,\"v\":[", t);
        for (int i = 0; i < n; i++) {
            float v = 0.0f;
            if (vm_read(pid, addrs[i], &v, 4) != 4) v = 1e9f;
            if (!(v == v) || v > 1e30f || v < -1e30f) v = 1e9f;
            printf("%s%.6f", i ? "," : "", v);
        }
        printf("]}");
        putchar(10);
        if (r + 1 < rounds) usleep((useconds_t)interval_ms * 1000);
    }
    return 0;
}

static void usage(void) {
    puts("usage:");
    puts("  nrthp --pid N --probe");
    puts("  nrthp --pid N --find LO,HI [--stable-ms MS] [--tol F] [--limit N] [--all-rw]");
    puts("  nrthp --pid N --watch A,B,C --rounds N --interval MS");
}

int main(int argc, char **argv) {
    int pid = 0, probe = 0, all_rw = 0, limit = 60, rounds = 6, interval = 600;
    int stable_ms = 2500;
    float lo = 0.0f, hi = 1.0f, tol = 0.0005f;
    const char *find = NULL, *watch = NULL;
    setvbuf(stdout, NULL, _IOLBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--probe")) probe = 1;
        else if (!strcmp(argv[i], "--all-rw")) all_rw = 1;
        else if (!strcmp(argv[i], "--find") && i + 1 < argc) find = argv[++i];
        else if (!strcmp(argv[i], "--watch") && i + 1 < argc) watch = argv[++i];
        else if (!strcmp(argv[i], "--limit") && i + 1 < argc) limit = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--rounds") && i + 1 < argc) rounds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--interval") && i + 1 < argc) interval = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--stable-ms") && i + 1 < argc) stable_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--tol") && i + 1 < argc) tol = (float)atof(argv[++i]);
        else { usage(); return 1; }
    }
    if (!pid) { usage(); return 1; }
    if (load_maps(pid, !all_rw) < 0) return 2;
    NRT_LOGI("[maps] rw segments=%d bytes=%.1f MB", g_nseg,
             total_bytes() / 1048576.0);

    if (probe) return 0;
    if (watch) return do_watch(pid, watch, rounds, interval);
    if (!find) { usage(); return 1; }
    if (sscanf(find, "%f,%f", &lo, &hi) != 2) { NRT_LOGE("bad --find"); return 1; }
    if (hi < lo) { float t = lo; lo = hi; hi = t; }

    g_c = malloc((size_t)MAX_CAND * sizeof(cand_t));
    if (!g_c) { NRT_LOGE("malloc failed"); return 2; }

    if (scan_all(pid, lo, hi) <= 0) { NRT_LOGE("no candidates"); return 0; }
    if (stable_ms > 0) {
        usleep((useconds_t)stable_ms * 1000);
        refine_stable(pid, lo, hi, tol);
    }

    long shown = g_nc < limit ? g_nc : limit;
    printf("{\"candidates\":%ld,\"shown\":%ld,\"lo\":%.4f,\"hi\":%.4f,\"top\":[",
           g_nc, shown, lo, hi);
    for (long i = 0; i < shown; i++)
        printf("%s{\"addr\":\"0x%llx\",\"v\":%.6f}", i ? "," : "",
               (unsigned long long)g_c[i].addr, g_c[i].v);
    printf("]}");
    putchar(10);
    return 0;
}
