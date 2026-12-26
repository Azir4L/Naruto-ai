/*
 * nrtcd.c —— 技能冷却的内存探测器（不信 UI，直接读进程内存）
 *
 * 为什么需要它：视觉判 CD 有两个死穴
 *   ① 技能特效会盖住按钮，饱和度反弹 → 明明在 CD 却判成可用
 *   ② 头像类按钮常驻灰雾，写死阈值必然误判
 * 结果就是「按了没反应 / 按了不知道成不成」，策略层只能瞎按。
 *
 * 做法（页级 hash 差分，不用全内存穷举）：
 *   1. 给所有 rw 段每 4KB 算一个 FNV-1a hash
 *   2. 触发一次技能点击
 *   3. 再算一遍，hash 变了的页 = 「这次点击影响到的页」
 *   4. 在这些页里找 float ∈ [min,max]，且随后几轮**单调递减**的地址
 *   5. 输出的就是候选 CD 变量（值是剩余秒数）
 *
 * 用法：
 *   nrtcd --pid 6129 --trigger "act1 10" --rounds 4 --interval 250
 *   nrtcd --pid 6129 --watch 0x7f1234abcd,0x7f1234abce --rounds 6
 *   nrtcd --pid 6129 --probe            # 只统计 rw 段规模，不改动任何东西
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
#include <arpa/inet.h>
#include <netinet/in.h>
#include <sys/socket.h>
#include <sys/uio.h>

#include "common/nrt.h"

#define PAGE_SZ 4096
#define MAX_SEGS 4096

typedef struct {
    uint64_t lo, hi;
    char name[64];
} seg_t;

typedef struct {
    uint64_t addr;
    uint32_t hash;
} pghash_t;

typedef struct {
    uint64_t addr;
    float v0;
    float vlast;
    int hits;      /* 连续递减次数 */
    int samples;   /* 采样总次数 */
} cand_t;

static seg_t g_segs[MAX_SEGS];
static int g_nseg = 0;

/* ---------------- 基础 ---------------- */

static ssize_t vm_read(int pid, uint64_t addr, void *buf, size_t n) {
    struct iovec local = { buf, n };
    struct iovec remote = { (void *)(uintptr_t)addr, n };
    return process_vm_readv(pid, &local, 1, &remote, 1, 0);
}

static int name_skip(const char *name) {
    /* 这些区域跟游戏逻辑无关，全是噪音源：
       dalvik 堆（几百 MB、每帧都在动）、图形/音频缓冲、以及 ART 镜像 */
    static const char *bad[] = {
        "dalvik", "boot", "[stack]", "[heap]", "libc_malloc",
        "gralloc", "EGL", "GL", "audio", "media", "vvar", "vdso",
        "vsyscall", "jit", "profiler", NULL
    };
    for (int i = 0; bad[i]; i++)
        if (strstr(name, bad[i])) return 1;
    return 0;
}

/* 只留游戏自己的数据区：
     · libil2cpp / libunity / libmain / libxlua 的 rw 段（il2cpp 的堆就在这里）
     · 大小在 64KB ~ 64MB 之间的匿名段（Unity 自己的 malloc arena）
   排除 dalvik 巨型堆 —— 它每帧 churn，一次差分就是几千个假候选。 */
static int load_maps(int pid, int game_only) {
    char path[128];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) { NRT_LOGE("open %s: %s", path, strerror(errno)); return -1; }

    char line[512];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAX_SEGS) {
        uint64_t lo, hi;
        char perms[8] = {0};
        char name[64] = {0};
        int nf = sscanf(line, "%lx-%lx %7s %*s %*s %*s %63[^\n]", &lo, &hi, perms, name);
        if (nf < 3) continue;
        /* 只关心可读且可写的段；r-x 是代码，不会存 CD */
        if (perms[0] != 'r' || perms[1] != 'w') continue;

        char *p = name;
        while (*p == ' ') p++;
        if (game_only) {
            if (name_skip(p)) continue;
            uint64_t sz = hi - lo;
            int is_game_lib = strstr(p, "libil2cpp") || strstr(p, "libunity") ||
                              strstr(p, "libmain") || strstr(p, "libxlua") ||
                              strstr(p, "lib_burst") || strstr(p, "libunityPlugin");
            int small_anon = (p[0] == '\0' || !strncmp(p, "[anon", 5)) &&
                             sz >= 65536 && sz <= (64ull << 20);
            if (!is_game_lib && !small_anon) continue;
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

static uint32_t fnv1a(const uint8_t *p, size_t n) {
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < n; i++) { h ^= p[i]; h *= 16777619u; }
    return h;
}

/* 给所有 rw 段做页 hash。返回页数，*out 由调用方 free */
static long snapshot(int pid, pghash_t **out) {
    long cap = 1 << 16, n = 0;
    pghash_t *arr = malloc(sizeof(pghash_t) * cap);
    if (!arr) return -1;
    uint8_t *buf = malloc(PAGE_SZ);
    if (!buf) { free(arr); return -1; }

    for (int s = 0; s < g_nseg; s++) {
        uint64_t a = g_segs[s].lo;
        while (a < g_segs[s].hi) {
            size_t want = (size_t)(g_segs[s].hi - a);
            if (want > PAGE_SZ) want = PAGE_SZ;
            ssize_t got = vm_read(pid, a, buf, want);
            uint32_t h = (got > 0) ? fnv1a(buf, (size_t)got) : 0xDEADBEEFu;
            if (n == cap) {
                cap *= 2;
                pghash_t *bigger = realloc(arr, sizeof(pghash_t) * cap);
                if (!bigger) { free(arr); free(buf); return -1; }
                arr = bigger;
            }
            arr[n].addr = a;
            arr[n].hash = h;
            n++;
            a += PAGE_SZ;
        }
    }
    free(buf);
    *out = arr;
    return n;
}

/* ---------------- 触发 ---------------- */

static int send_cmd(const char *cmd, int port) {
    int fd = socket(AF_INET, SOCK_STREAM, 0);
    if (fd < 0) return -1;
    struct sockaddr_in sa;
    memset(&sa, 0, sizeof(sa));
    sa.sin_family = AF_INET;
    sa.sin_port = htons((uint16_t)port);
    sa.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (connect(fd, (struct sockaddr *)&sa, sizeof(sa)) < 0) {
        close(fd);
        return -1;
    }
    size_t len = strlen(cmd);
    ssize_t w = write(fd, cmd, len);
    if (w > 0 && cmd[len - 1] != '\n') write(fd, "\n", 1);
    close(fd);
    return w > 0 ? 0 : -1;
}

/* ---------------- 候选扫描 ---------------- */

static int cmp_pg(const void *a, const void *b) {
    uint64_t x = ((const pghash_t *)a)->addr, y = ((const pghash_t *)b)->addr;
    return x < y ? -1 : (x > y ? 1 : 0);
}

/* 在变化页里扫 float 候选 */
static long scan_candidates(int pid, const pghash_t *ch, long nch,
                            float vmin, float vmax, cand_t **out) {
    long cap = 1 << 14, n = 0;
    cand_t *arr = malloc(sizeof(cand_t) * cap);
    if (!arr) return -1;
    uint8_t *buf = malloc(PAGE_SZ);
    if (!buf) { free(arr); return -1; }

    for (long i = 0; i < nch; i++) {
        ssize_t got = vm_read(pid, ch[i].addr, buf, PAGE_SZ);
        if (got < 4) continue;
        for (ssize_t off = 0; off + 4 <= got; off += 4) {
            float v;
            memcpy(&v, buf + off, 4);
            if (!(v >= vmin && v <= vmax)) continue;       /* 同时滤掉 NaN */
            if (n == cap) {
                cap *= 2;
                cand_t *bigger = realloc(arr, sizeof(cand_t) * cap);
                if (!bigger) { free(arr); free(buf); return -1; }
                arr = bigger;
            }
            arr[n].addr = ch[i].addr + (uint64_t)off;
            arr[n].v0 = v;
            arr[n].vlast = v;
            arr[n].hits = 0;
            arr[n].samples = 1;
            n++;
        }
    }
    free(buf);
    *out = arr;
    return n;
}

/* 按页批量读，刷新候选的值 */
static void refresh(int pid, cand_t *c, long n) {
    uint8_t buf[PAGE_SZ];
    uint64_t cur_page = 0;
    int loaded = 0;
    for (long i = 0; i < n; i++) {
        uint64_t page = c[i].addr & ~(uint64_t)(PAGE_SZ - 1);
        if (!loaded || page != cur_page) {
            ssize_t got = vm_read(pid, page, buf, PAGE_SZ);
            loaded = (got == PAGE_SZ);
            cur_page = page;
            if (!loaded) continue;
        }
        uint32_t off = (uint32_t)(c[i].addr - cur_page);
        if (off + 4 > PAGE_SZ) continue;
        float v;
        memcpy(&v, buf + off, 4);
        /* 递减（允许一点点浮点抖动） */
        if (v < c[i].vlast && v >= -0.001f) c[i].hits++;
        c[i].vlast = v;
        c[i].samples++;
    }
}

static int cmp_cand(const void *a, const void *b) {
    const cand_t *x = a, *y = b;
    if (x->hits != y->hits) return y->hits - x->hits;
    return x->addr < y->addr ? -1 : (x->addr > y->addr ? 1 : 0);
}

/* ---------------- 主流程 ---------------- */

/* ---------------- 值域扫描（Cheat Engine 式） ---------------- */

/*
 * 页 hash 差分只告诉我们「哪些页变了」，一次能出几十万候选。
 * 更有效的路子是值域过滤：技能 CD 是个已知数量级的秒数，
 * 按下去立刻处在高位，两秒后落到低位 —— 用两段值域交集就能把
 * 几十万压到个位数。
 *
 *   nrtcd --pid N --trigger "'act1 9'" --vh 6,10 --vh2 3,7 --gap-ms 2000
 *     --vh  按下后立即匹配的值域
 *     --vh2 等 gap-ms 后再匹配的值域（同一批地址）
 */
static long value_hunt(int pid, float lo1, float hi1, float lo2, float hi2,
                       cand_t **out, int *nseg_used) {
    long cap = 1 << 12, n = 0;
    cand_t *arr = malloc(sizeof(cand_t) * cap);
    if (!arr) return -1;
    uint8_t *buf = malloc(PAGE_SZ);
    if (!buf) { free(arr); return -1; }

    for (int s = 0; s < g_nseg; s++) {
        uint64_t a = g_segs[s].lo;
        while (a < g_segs[s].hi) {
            size_t want = (size_t)(g_segs[s].hi - a);
            if (want > PAGE_SZ) want = PAGE_SZ;
            ssize_t got = vm_read(pid, a, buf, want);
            if (got >= 4) {
                for (ssize_t off = 0; off + 4 <= got; off += 4) {
                    float v;
                    memcpy(&v, buf + off, 4);
                    if (!(v >= lo1 && v <= hi1)) continue;
                    if (n == cap) {
                        cap *= 2;
                        cand_t *b2 = realloc(arr, sizeof(cand_t) * cap);
                        if (!b2) { free(arr); free(buf); return -1; }
                        arr = b2;
                    }
                    arr[n].addr = a + (uint64_t)off;
                    arr[n].v0 = v; arr[n].vlast = v;
                    arr[n].hits = 0; arr[n].samples = 1;
                    n++;
                }
            }
            a += PAGE_SZ;
        }
    }
    free(buf);
    *nseg_used = n;
    *out = arr;
    return n;
}

/* 保留第二批值域内的地址（原地压缩） */
static long value_refine(int pid, cand_t *arr, long n, float lo2, float hi2) {
    uint8_t buf[PAGE_SZ];
    long keep = 0;
    uint64_t cur_page = 0;
    int loaded = 0;
    for (long i = 0; i < n; i++) {
        uint64_t page = arr[i].addr & ~(uint64_t)(PAGE_SZ - 1);
        if (!loaded || page != cur_page) {
            ssize_t got = vm_read(pid, page, buf, PAGE_SZ);
            loaded = (got == PAGE_SZ);
            cur_page = page;
            if (!loaded) continue;
        }
        uint32_t off = (uint32_t)(arr[i].addr - cur_page);
        float v;
        memcpy(&v, buf + off, 4);
        if (!(v >= lo2 && v <= hi2)) continue;
        arr[keep] = arr[i];
        arr[keep].vlast = v;
        keep++;
    }
    return keep;
}

static long now_ms(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long)ts.tv_sec * 1000L + ts.tv_nsec / 1000000L;
}

static void usage(void) {
    printf(
        "nrtcd " NRT_VERSION " —— 技能冷却内存探测\n"
        "  --pid N              目标进程（必填）\n"
        "  --probe              只统计 rw 段规模\n"
        "  --trigger \"cmd\"      差分前发送的设备指令（默认 act1 10）\n"
        "  --port N             指令端口（默认 9701）\n"
        "  --delay-ms N         触发后等待多久再取第二快照（默认 220）\n"
        "  --rounds N           触发后继续采样轮数（默认 4）\n"
        "  --interval N         采样间隔毫秒（默认 250）\n"
        "  --min X --max Y      候选 float 范围（默认 0.2 ~ 120）\n"
        "  --top N              只输出前 N 个候选（默认 20）\n"
        "  --watch a,b,c        不扫描，只持续观察给定地址\n"
        "  --vh LO,HI           值域扫描第一批（按下后立即）\n"
        "  --vh2 LO,HI          值域扫描第二批（gap-ms 之后）\n"
        "  --gap-ms N           两批之间的间隔（默认 2000）\n"
        "  --no-rate            关掉「每秒掉 1」的速率过滤\n");
}

int main(int argc, char **argv) {
    int pid = 0, port = 9701, delay_ms = 220, rounds = 4, interval = 250, top = 20;
    float vmin = 0.2f, vmax = 120.0f;
    const char *trigger = "act1 10";
    int probe = 0;
    int game_only = 1;
    int no_rate = 0;
    float vh_lo = -1e9f, vh_hi = 0, vh2_lo = -1e9f, vh2_hi = 0;
    int gap_ms = 2000;
    char watch[1024] = {0};

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--port") && i + 1 < argc) port = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--delay-ms") && i + 1 < argc) delay_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--rounds") && i + 1 < argc) rounds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--interval") && i + 1 < argc) interval = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--min") && i + 1 < argc) vmin = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--max") && i + 1 < argc) vmax = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--top") && i + 1 < argc) top = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--trigger") && i + 1 < argc) trigger = argv[++i];
        else if (!strcmp(argv[i], "--watch") && i + 1 < argc)
            snprintf(watch, sizeof(watch), "%s", argv[++i]);
        else if (!strcmp(argv[i], "--probe")) probe = 1;
        else if (!strcmp(argv[i], "--all-rw")) game_only = 0;
        else if (!strcmp(argv[i], "--no-rate")) no_rate = 1;
        else if (!strcmp(argv[i], "--vh") && i + 1 < argc)
            sscanf(argv[++i], "%f,%f", &vh_lo, &vh_hi);
        else if (!strcmp(argv[i], "--vh2") && i + 1 < argc)
            sscanf(argv[++i], "%f,%f", &vh2_lo, &vh2_hi);
        else if (!strcmp(argv[i], "--gap-ms") && i + 1 < argc) gap_ms = atoi(argv[++i]);
        else { usage(); return 1; }
    }
    if (!pid) { usage(); return 1; }

    if (load_maps(pid, game_only) < 0) return 2;

    uint64_t total = 0;
    for (int i = 0; i < g_nseg; i++) total += g_segs[i].hi - g_segs[i].lo;
    NRT_LOGI("rw segments=%d  bytes=%.1f MB", g_nseg, total / 1048576.0);

    if (probe) {
        for (int i = 0; i < g_nseg && i < 40; i++)
            printf("  %012lx-%012lx  %6.1f MB  %s\n", g_segs[i].lo, g_segs[i].hi,
                   (g_segs[i].hi - g_segs[i].lo) / 1048576.0, g_segs[i].name);
        return 0;
    }

    /* --watch：只盯指定地址，不做差分 */
    if (watch[0]) {
        cand_t c[64];
        long n = 0;
        char *p = watch;
        while (*p && n < 64) {
            uint64_t a = strtoull(p, &p, 0);
            c[n].addr = a; c[n].v0 = 0; c[n].vlast = 0;
            c[n].hits = 0; c[n].samples = 0;
            n++;
            while (*p == ',' || *p == ' ') p++;
        }
        long t0 = now_ms();
        printf("{\"watch\":[");
        for (int r = 0; r <= rounds; r++) {
            refresh(pid, c, n);
            if (r) printf(",");
            printf("{\"t\":%ld,\"v\":[", now_ms() - t0);
            for (long i = 0; i < n; i++)
                printf("%s%.4f", i ? "," : "", c[i].vlast);
            printf("]}");
            fflush(stdout);
            usleep(interval * 1000);
        }
        printf("]}\n");
        return 0;
    }

    /* --vh/--vh2：值域两段交集，Cheat Engine 的经典打法。
       CD 是个秒数，按下去立刻在高位、两秒后落到低位，
       两段值域一交，几十万候选只剩个位数。 */
    if (vh_lo > -1e9f) {
        NRT_LOGI("value hunt [%.2f,%.2f] then [%.2f,%.2f] gap=%dms",
                 vh_lo, vh_hi, vh2_lo, vh2_hi, gap_ms);
        if (send_cmd(trigger, port) != 0)
            NRT_LOGE("触发失败（nrtact 在跑吗？端口 %d）", port);
        else
            NRT_LOGI("triggered: %s", trigger);

        cand_t *c = NULL;
        int n1 = 0;
        long nc = value_hunt(pid, vh_lo, vh_hi, vh2_lo, vh2_hi, &c, &n1);
        if (nc < 0) { NRT_LOGE("值域扫描失败"); return 3; }
        NRT_LOGI("pass1 = %ld", nc);

        usleep(gap_ms * 1000);

        long keep = value_refine(pid, c, nc, vh2_lo, vh2_hi);
        NRT_LOGI("pass2 = %ld", keep);

        printf("{\"pass1\":%ld,\"pass2\":%ld,\"addrs\":[", nc, keep);
        for (long i = 0; i < keep && i < 200; i++)
            printf("%s{\"addr\":\"0x%lx\",\"v\":%.4f}", i ? "," : "",
                   (unsigned long)c[i].addr, c[i].vlast);
        printf("]}\n");
        free(c);
        return 0;
    }

    NRT_LOGI("snapshot 1…");
    pghash_t *a = NULL;
    long na = snapshot(pid, &a);
    if (na <= 0) { NRT_LOGE("snapshot1 失败"); return 3; }
    NRT_LOGI("pages=%ld", na);

    if (send_cmd(trigger, port) != 0)
        NRT_LOGE("触发失败（nrtact 在跑吗？端口 %d）", port);
    else
        NRT_LOGI("triggered: %s", trigger);

    usleep(delay_ms * 1000);

    NRT_LOGI("snapshot 2…");
    pghash_t *b = NULL;
    long nb = snapshot(pid, &b);
    if (nb <= 0) { free(a); NRT_LOGE("snapshot2 失败"); return 3; }

    /* 归并找变化的页 */
    qsort(a, (size_t)na, sizeof(pghash_t), cmp_pg);
    qsort(b, (size_t)nb, sizeof(pghash_t), cmp_pg);

    pghash_t *ch = malloc(sizeof(pghash_t) * (size_t)(na < nb ? na : nb));
    long nch = 0;
    for (long i = 0, j = 0; i < na && j < nb;) {
        if (a[i].addr == b[j].addr) {
            if (a[i].hash != b[j].hash) ch[nch++] = b[j];
            i++; j++;
        } else if (a[i].addr < b[j].addr) i++;
        else j++;
    }
    free(a); free(b);
    NRT_LOGI("changed pages=%ld (%.1f%% of %ld)",
             nch, 100.0 * nch / (double)(na > 0 ? na : 1), na);

    cand_t *c = NULL;
    long nc = scan_candidates(pid, ch, nch, vmin, vmax, &c);
    free(ch);
    if (nc <= 0) { NRT_LOGE("变化页里没有候选 float"); return 0; }
    NRT_LOGI("candidates=%ld in [%.2f,%.2f]", nc, vmin, vmax);

    /* 继续采样，只留「持续递减」的 */
    for (int r = 0; r < rounds; r++) {
        usleep(interval * 1000);
        refresh(pid, c, nc);
    }

    qsort(c, (size_t)nc, sizeof(cand_t), cmp_cand);

    printf("{\"changed_pages\":%ld,\"candidates\":%ld,\"min_hits\":%d,\"top\":[\n",
           nch, nc, rounds);
    int shown = 0;
    for (long i = 0; i < nc && shown < top; i++) {
        if (c[i].hits < 1) continue;
        /* 关键过滤：真 CD 每秒只掉 1.0，所以从 v0 到 v 的落差必须
           ≈ 采样经过的秒数。这一条把「跟着动画抖动的噪音」全干掉。 */
        float drop = c[i].v0 - c[i].vlast;
        float secs = (float)(rounds * interval) / 1000.0f;
        if (!no_rate) {
            if (drop < secs * 0.5f || drop > secs * 1.6f) continue;
            if (c[i].v0 < 2.0f) continue;          /* CD 时长至少 2 秒 */
            if (c[i].hits < rounds - 1) continue;  /* 每一轮都得在掉 */
        } else {
            if (c[i].hits < rounds - 1) continue;
        }
        printf("%s{\"addr\":\"0x%lx\",\"v0\":%.4f,\"v\":%.4f,\"hits\":%d,\"samples\":%d}",
               shown ? "," : "", (unsigned long)c[i].addr, c[i].v0,
               c[i].vlast, c[i].hits, c[i].samples);
        shown++;
    }
    printf("\n],\"shown\":%d}\n", shown);
    free(c);
    return 0;
}
