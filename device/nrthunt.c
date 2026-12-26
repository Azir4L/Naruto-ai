/*
 * nrthunt.c -- 按「时序相关性」在游戏内存里定位数值（血量/能量/CD）
 *
 * 问题的本质：值域筛选毫无意义。0.1~0.35 之间的 float 有 66 万个，
 * 因为游戏里到处是归一化的小数（颜色、透明度、进度条、缩放）。
 *
 * 唯一可靠的判据是 **随时间变化的形态**：
 *   · 血量：只在自己/对手受伤时向下跳，其余时间恒定
 *   · 能量：缓慢单调回升，放技能时向下跳
 *   · CD  ：单调递减到 0 然后停住
 * 所以这个程序做的是「采样一条时间线，然后按形态打分」。
 *
 * 用法（三个模式）：
 *   nrthunt --pid N --probe
 *   nrthunt --pid N --sample SECS --hz HZ --range LO,HI --out /data/local/tmp/hp.bin
 *   nrthunt --pid N --analyze /data/local/tmp/hp.bin [--min-drop 0.004] [--top 30]
 *
 * 采样文件格式（小端）：
 *   u32 magic 0x4E525448 ("NRTH") + u32 count + u32 rounds + u32 hz
 *   per round: u64 t_ms + count x f32
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <math.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>
#include <unistd.h>
#include <sys/uio.h>

#include "common/nrt.h"

#define PAGE_SZ   4096
#define MAX_SEGS  24576
#define MAX_CAND  3000000   /* 3M x 12B = 36MB，1200万会分配 144MB 把游戏挤爆 */
#define MAGIC     0x4E525448u   /* "NRTH" */

typedef struct { uint64_t lo, hi; char name[64]; } seg_t;

static seg_t g_segs[MAX_SEGS];
static int   g_nseg = 0;
static int   g_i32 = 0;
static int   g_f64 = 0;          /* f64 量纲：xLua 的 number 就是 double，血量可能存这里 */
static long  g_exact = 0;
static int   g_drop = 0;
static int   g_near = 0;         /* --near-anchor VALUE --span N: 只在满值锚点邻域里差分 */
static long  g_anchor = 0;
static int   g_span = 64;
static int   g_throttle_ms = 0;   /* 每扫 N MB 让出 CPU 一次，避免把游戏拖到 ANR */
static int   g_chunk_mb = 8;          /* --drop: 两快照差分，找「下降了合理量」的 int32 */
static int   g_gap_ms = 6000;
static long  g_dmin = 5000, g_dmax = 2500000;
static int   g_dmin_set = 0, g_dmax_set = 0;
static double g_dminf = 0.01, g_dmaxf = 1.05;
static double g_flo = 0.0, g_fhi = 1.05;
static long  g_vlo = 0, g_vhi = 1;   /* 默认 0..1（float 归一化）；--i32 时由 CLI 改成血量区间 */   /* >0 时只收「int32 恰好等于该值」的地址（血量满值 3105960） */   /* 1 = 按 int32 扫描（血量是 3105960 这种整数，不是 0~1 浮点） */
static float g_slo = 0.0f, g_shi = 1.05f;   /* 分析时的合理值域 */
static int    g_pair = 0;                    /* --pair: 按「当前/最大」结构成对扫描 */
static double g_prlo = 0.30, g_prhi = 0.99;  /* --ratio LO,HI：cur/max 的比例窗 */
static int    g_stride = 4;                  /* --stride N：第二个值的偏移 = A + N（步进仍 4） */
static int    g_pf64 = 0;                    /* --pair-f64：两个值都按 8 字节 double 读 */
static int    g_pmax_set = 0;                /* --pair-max LO,HI：约束配对里第二个值（max） */
static double g_pmax_lo = 0.0, g_pmax_hi = 0.0;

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


/* 分块限速：全量扫 1.8GB 会瞬间占满 CPU，游戏主线程抢不到时间片就 ANR。
   每读 chunk_mb 就让出一次（nanosleep），把扫描摊成 1-2 秒的"温和"过程。 */
static int g_scan_mb = 0;
static void throttle_tick(size_t bytes) {
    if (g_throttle_ms <= 0) return;
    g_scan_mb += (int)(bytes / 1048576);
    if (g_scan_mb < g_chunk_mb) return;
    g_scan_mb = 0;
    struct timespec ts;
    ts.tv_sec = g_throttle_ms / 1000;
    ts.tv_nsec = (long)(g_throttle_ms % 1000) * 1000000L;
    nanosleep(&ts, NULL);
}

static int do_probe(void) {
    uint64_t t = 0;
    for (int i = 0; i < g_nseg; i++) t += g_segs[i].hi - g_segs[i].lo;
    NRT_LOGI("[maps] rw segments=%d bytes=%.1f MB", g_nseg, t / 1048576.0);
    return 0;
}

/* ---------------- 采样 ---------------- */
static int do_sample(int pid, double secs, double hz, float lo, float hi,
                     const char *out) {
    uint8_t *buf = malloc(PAGE_SZ);
    uint64_t *addrs = malloc((size_t)MAX_CAND * sizeof(uint64_t));
    float *vals = malloc((size_t)MAX_CAND * sizeof(float));
    if (!buf || !addrs || !vals) { NRT_LOGE("malloc failed"); return 2; }

    /* 第一遍：按值域收集候选（这一步只是缩小范围，不做判定） */
    long nc = 0;
    double t0 = now_ms();
    int step = g_f64 ? 8 : 4;
    for (int s = 0; s < g_nseg && nc < MAX_CAND; s++) {
        for (uint64_t a = g_segs[s].lo; a < g_segs[s].hi && nc < MAX_CAND; a += PAGE_SZ) {
            size_t want = PAGE_SZ;
            if (a + want > g_segs[s].hi) want = g_segs[s].hi - a;
            ssize_t got = vm_read(pid, a, buf, want);
            if (got <= 0) continue;
            for (size_t o = 0; o + (size_t)step <= (size_t)got; o += step) {
                float v;
                if (g_exact) {
                    int32_t iv;
                    memcpy(&iv, buf + o, 4);
                    if (iv != (int32_t)g_exact) continue;
                    v = (float)iv;
                } else if (g_f64) {
                    double dv;
                    memcpy(&dv, buf + o, 8);
                    if (!(dv >= (double)lo && dv <= (double)hi)) continue;
                    v = (float)dv;
                } else if (g_i32) {
                    int32_t iv;
                    memcpy(&iv, buf + o, 4);
                    v = (float)iv;
                    if (!(v >= lo && v <= hi)) continue;
                } else {
                    memcpy(&v, buf + o, 4);
                    if (!(v >= lo && v <= hi)) continue;
                }
                if (nc >= MAX_CAND) break;
                addrs[nc++] = a + o;
            }
        }
    }
    if (g_exact)
        NRT_LOGI("[cand] %ld addresses == %ld (%.0f ms)", nc, g_exact, now_ms() - t0);
    else
        NRT_LOGI("[cand] %ld addresses in [%.3f,%.3f] (%.0f ms)", nc, lo, hi,
                 now_ms() - t0);
    if (nc == 0) { free(buf); free(addrs); return 0; }

    /* 稳定筛选：等 1 秒再读一遍，丢掉已经变了的（动画/计时器全在这里被砍掉） */
    usleep(1000000);
    long keep = 0;
    for (long i = 0; i < nc; i++) {
        float v;
        uint64_t page = addrs[i] & ~(uint64_t)(PAGE_SZ - 1);
        size_t off = (size_t)(addrs[i] - page);
        if (vm_read(pid, page, buf, PAGE_SZ) <= (ssize_t)(off + step)) continue;
        if (g_exact) {
            int32_t iv;
            memcpy(&iv, buf + off, 4);
            if (iv != (int32_t)g_exact) continue;
            v = (float)iv;
        } else if (g_f64) {
            double dv;
            memcpy(&dv, buf + off, 8);
            if (!(dv >= (double)lo && dv <= (double)hi)) continue;
            v = (float)dv;
        } else if (g_i32) {
            int32_t iv;
            memcpy(&iv, buf + off, 4);
            v = (float)iv;
            if (!(v >= lo && v <= hi)) continue;
        } else {
            memcpy(&v, buf + off, 4);
            if (!(v >= lo && v <= hi)) continue;
        }
        vals[keep] = v;
        addrs[keep] = addrs[i];
        keep++;
    }
    nc = keep;
    NRT_LOGI("[stable] %ld addresses survived 1s hold", nc);

    /* 正式采样 */
    int rounds = (int)(secs * hz);
    if (rounds < 4) rounds = 4;
    if (rounds > 2000) rounds = 2000;
    int interval = (int)(1000.0 / hz);
    int fd = open(out, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) { NRT_LOGE("open %s: %s", out, strerror(errno)); return 2; }
    uint32_t hdr[4] = { MAGIC, (uint32_t)nc, (uint32_t)rounds, (uint32_t)hz };
    if (write(fd, hdr, sizeof(hdr)) != (ssize_t)sizeof(hdr)) { close(fd); return 2; }
    /* 值类型标记塞在 hz 高位，让 --analyze 知道该按 int32 / f64 / float 解读 */
    if (g_i32 || g_f64) {
        off_t pos = lseek(fd, 12, SEEK_SET);
        uint32_t hh = (uint32_t)hz | (g_f64 ? 0x40000000u : 0x80000000u);
        if (pos >= 0) write(fd, &hh, 4);
        lseek(fd, 0, SEEK_END);
    }
    /* 地址表紧跟在头后面，否则 --analyze 只能给出序号，无法回读验证 */
    if (write(fd, addrs, (size_t)nc * sizeof(uint64_t)) !=
        (ssize_t)((size_t)nc * sizeof(uint64_t))) { close(fd); return 2; }

    float *cur = malloc((size_t)nc * sizeof(float));
    for (int r = 0; r < rounds; r++) {
        uint64_t t = (uint64_t)now_ms();
        write(fd, &t, 8);
        for (long i = 0; i < nc; i++) {
            uint64_t page = addrs[i] & ~(uint64_t)(PAGE_SZ - 1);
            size_t off = (size_t)(addrs[i] - page);
            float v = 1e9f;
            if (vm_read(pid, page, buf, PAGE_SZ) > (ssize_t)(off + step)) {
                if (g_exact) {
                    int32_t iv;
                    memcpy(&iv, buf + off, 4);
                    v = (float)iv;
                } else if (g_f64) {
                    double dv;
                    memcpy(&dv, buf + off, 8);
                    v = (float)dv;
                } else if (g_i32) {
                    int32_t iv;
                    memcpy(&iv, buf + off, 4);
                    v = (float)iv;
                } else {
                    memcpy(&v, buf + off, 4);
                }
            }
            if (!(v == v) || v > 1e30f || v < -1e30f) v = 1e9f;
            cur[i] = v;
        }
        write(fd, cur, (size_t)nc * sizeof(float));
        if (r + 1 < rounds) usleep((useconds_t)interval * 1000);
    }
    close(fd);
    NRT_LOGI("[sample] %d rounds x %ld addrs -> %s", rounds, nc, out);
    free(cur); free(buf); free(addrs); free(vals);
    return 0;
}


/* ---------------- 地址表筛选（低内存） ----------------
 *
 * 为什么需要这个：全量扫一次要 malloc 3M×12B ≈ 36MB，加上游戏自身占 3.3GB，
 * 在 8GB 的雷电实例上很容易把游戏挤爆（实测反复被 system 静默杀掉）。
 *
 * 所以改成两段式：
 *   1) 只扫一次 ——sample，拿到地址表（几万个地址）
 *   2) 之后所有"值变了没 / 还在这区间吗"的判断，都用 --refine 逐地址读回，
 *      内存占用只有地址表本身（几万×8B ≈ 几百 KB），永远安全。
 *
 *   --refine IN.bin --lo F --hi F --out OUT.bin
 *   输出与 --sample 同格式（rounds=1，时间戳=现在），可直接再喂给 --refine / --watch。
 */
static int do_refine(int pid, const char *in, float lo, float hi, const char *out) {
    FILE *f = fopen(in, "rb");
    if (!f) { NRT_LOGE("open %s: %s", in, strerror(errno)); return 2; }
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, f) != 4 || hdr[0] != MAGIC) {
        NRT_LOGE("bad file"); fclose(f); return 2;
    }
    long nc = hdr[1];
    int rounds = (int)(hdr[2]);
    int i32 = (hdr[3] & 0x80000000u) != 0;
    int f64 = (hdr[3] & 0x40000000u) != 0;
    g_i32 = i32;
    g_f64 = f64;

    uint64_t *addrs = malloc((size_t)nc * sizeof(uint64_t));
    if (!addrs || fread(addrs, sizeof(uint64_t), (size_t)nc, f) != (size_t)nc) {
        NRT_LOGE("address table truncated"); fclose(f); free(addrs); return 2;
    }
    fclose(f);
    NRT_LOGI("[refine] in=%ld addrs x %d rounds type=%s range=[%.6f,%.6f]",
             nc, rounds, i32 ? "int32" : "float", lo, hi);

    uint64_t *keep = malloc((size_t)nc * sizeof(uint64_t));
    float *keepv = malloc((size_t)nc * sizeof(float));
    if (!keep || !keepv) { NRT_LOGE("malloc failed"); free(addrs); free(keep); free(keepv); return 2; }
    long nk = 0;
    for (long i = 0; i < nc; i++) {
        float v = 1e9f;
        if (g_i32) {
            int32_t iv;
            if (vm_read(pid, addrs[i], &iv, 4) == 4) v = (float)iv;
        } else if (g_f64) {
            double dv;
            if (vm_read(pid, addrs[i], &dv, 8) == 8) v = (float)dv;
        } else {
            if (vm_read(pid, addrs[i], &v, 4) != 4) v = 1e9f;
        }
        if (!(v == v) || v > 1e30f || v < -1e30f) continue;
        if (v < lo || v > hi) continue;
        keep[nk] = addrs[i];
        keepv[nk] = v;
        nk++;
    }
    free(addrs);
    NRT_LOGI("[refine] %ld -> %ld survived", nc, nk);

    if (out) {
        FILE *g = fopen(out, "wb");
        if (!g) { NRT_LOGE("open %s: %s", out, strerror(errno)); free(keep); free(keepv); return 2; }
        uint32_t oh[4] = { MAGIC, (uint32_t)nk, 1u, hdr[3] };
        fwrite(oh, 4, 4, g);
        if (nk) fwrite(keep, sizeof(uint64_t), (size_t)nk, g);
        uint64_t t = (uint64_t)now_ms();
        fwrite(&t, 8, 1, g);
        if (nk) fwrite(keepv, sizeof(float), (size_t)nk, g);
        fclose(g);
        NRT_LOGI("[refine] wrote %s", out);
    } else {
        for (long i = 0; i < nk; i++)
            printf("{\"addr\":\"0x%llx\",\"v\":%.6f}%s",
                   (unsigned long long)keep[i], keepv[i], i + 1 == nk ? "" : ",");
        putchar(10);
    }
    free(keep); free(keepv);
    return 0;
}


/* ---------------- 比例筛选（与量纲无关） ----------------
 *
 * 血量到底存 0.9784 的 float、还是 3038871 的 int32、还是 97.84 的百分数，
 * 事先不知道；但「掉了多少比例」与量纲无关。
 *
 *   --refine-rel IN.bin --rlo 0.85 --rhi 0.90 --out OUT.bin
 *
 * 以 IN.bin 第一轮的值作基线，保留 now/base 落在 [rlo,rhi] 的地址。
 * 对「对手血量掉了 12%」这种事件，其他计数器（计时器、动画进度）极难同时
 * 出现同样的比例变化，所以这条判据比绝对数值强得多。
 */
static int do_refine_rel(int pid, const char *in, float rlo, float rhi, const char *out) {
    FILE *f = fopen(in, "rb");
    if (!f) { NRT_LOGE("open %s: %s", in, strerror(errno)); return 2; }
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, f) != 4 || hdr[0] != MAGIC) {
        NRT_LOGE("bad file"); fclose(f); return 2;
    }
    long nc = hdr[1];
    int rounds = (int)(hdr[2]);
    int i32 = (hdr[3] & 0x80000000u) != 0;
    int f64 = (hdr[3] & 0x40000000u) != 0;
    g_i32 = i32;
    g_f64 = f64;
    uint64_t *addrs = malloc((size_t)nc * sizeof(uint64_t));
    if (!addrs || fread(addrs, sizeof(uint64_t), (size_t)nc, f) != (size_t)nc) {
        NRT_LOGE("address table truncated"); fclose(f); free(addrs); return 2;
    }
    /* 只需要第一轮的基线值 */
    float *base = malloc((size_t)nc * sizeof(float));
    uint64_t t;
    if (!base || fread(&t, 8, 1, f) != 1 ||
        fread(base, sizeof(float), (size_t)nc, f) != (size_t)nc) {
        NRT_LOGE("baseline truncated"); fclose(f); free(addrs); free(base); return 2;
    }
    fclose(f);
    NRT_LOGI("[rel] in=%ld type=%s ratio=[%.4f,%.4f]", nc, i32 ? "int32" : "float", rlo, rhi);

    uint64_t *keep = malloc((size_t)nc * sizeof(uint64_t));
    float *keepv = malloc((size_t)nc * sizeof(float));
    float *keepb = malloc((size_t)nc * sizeof(float));
    if (!keep || !keepv || !keepb) { free(addrs); free(base); free(keep); free(keepv); free(keepb); return 2; }
    long nk = 0;
    for (long i = 0; i < nc; i++) {
        float b0 = base[i];
        if (!(b0 == b0) || b0 <= 0.0f || b0 > 1e30f) continue;
        float v = 1e9f;
        if (g_i32) {
            int32_t iv;
            if (vm_read(pid, addrs[i], &iv, 4) == 4) v = (float)iv;
        } else if (g_f64) {
            double dv;
            if (vm_read(pid, addrs[i], &dv, 8) == 8) v = (float)dv;
        } else {
            if (vm_read(pid, addrs[i], &v, 4) != 4) v = 1e9f;
        }
        if (!(v == v) || v > 1e30f || v < -1e30f || v == 1e9f) continue;
        float r = v / b0;
        if (r < rlo || r > rhi) continue;
        keep[nk] = addrs[i]; keepv[nk] = v; keepb[nk] = b0; nk++;
    }
    free(addrs); free(base);
    NRT_LOGI("[rel] %ld -> %ld survived", nc, nk);
    if (out) {
        FILE *g = fopen(out, "wb");
        if (!g) { NRT_LOGE("open %s", out); free(keep); free(keepv); free(keepb); return 2; }
        uint32_t oh[4] = { MAGIC, (uint32_t)nk, 1u, hdr[3] };
        fwrite(oh, 4, 4, g);
        if (nk) fwrite(keep, sizeof(uint64_t), (size_t)nk, g);
        uint64_t tt = (uint64_t)now_ms();
        fwrite(&tt, 8, 1, g);
        if (nk) fwrite(keepv, sizeof(float), (size_t)nk, g);
        fclose(g);
        NRT_LOGI("[rel] wrote %s", out);
    }
    for (long i = 0; i < nk && i < 40; i++)
        printf("{\"addr\":\"0x%llx\",\"base\":%.6f,\"v\":%.6f,\"ratio\":%.4f}%s",
               (unsigned long long)keep[i], keepb[i], keepv[i], keepv[i] / keepb[i],
               i + 1 == nk ? "" : ",");
    if (nk) putchar(10);
    free(keep); free(keepv); free(keepb);
    return 0;
}

/* ---------------- 形态分析 ---------------- */
typedef struct {
    uint64_t addr;
    int      idx;
    float    v0, vmin, vmax;
    int      ndrop;      /* 下降次数 */
    float    drop_sum;   /* 总下降量 */
    float    max_drop;   /* 单次最大下降 */
    int      nflat;      /* 基本不变的采样数 */
    int      nrise;
    float    score;
} stat_t;

static int cmp_score(const void *a, const void *b) {
    const stat_t *x = a, *y = b;
    if (x->score < y->score) return 1;
    if (x->score > y->score) return -1;
    return 0;
}

/* 需要地址索引：采样文件里没有地址，只有值。
   所以要让 --analyze 也重扫一遍地址。这里改成在采样阶段就把地址写进文件。 */

static int do_analyze(int pid, const char *in, float min_drop, int topn) {
    (void)pid;
    FILE *f = fopen(in, "rb");
    if (!f) { NRT_LOGE("open %s: %s", in, strerror(errno)); return 2; }
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, f) != 4 || hdr[0] != MAGIC) {
        NRT_LOGE("bad file"); fclose(f); return 2;
    }
    long nc = hdr[1];
    int rounds = (int)(hdr[2]);
    int i32 = (hdr[3] & 0x80000000u) != 0;
    int f64 = (hdr[3] & 0x40000000u) != 0;
    g_i32 = i32;
    g_f64 = f64;
    NRT_LOGI("[analyze] %ld addrs x %d rounds type=%s", nc, rounds,
             i32 ? "int32" : (f64 ? "f64" : "float"));

    uint64_t *addrs = malloc((size_t)nc * sizeof(uint64_t));
    if (!addrs || fread(addrs, sizeof(uint64_t), (size_t)nc, f) != (size_t)nc) {
        NRT_LOGE("address table truncated"); fclose(f); return 2;
    }

    /* 一次性读进内存做列式分析 */
    float *M = malloc((size_t)nc * rounds * sizeof(float));
    uint64_t *T = malloc((size_t)rounds * sizeof(uint64_t));
    if (!M || !T) { NRT_LOGE("malloc failed"); fclose(f); return 2; }
    for (int r = 0; r < rounds; r++) {
        if (fread(&T[r], 8, 1, f) != 1) { NRT_LOGE("truncated"); break; }
        if (fread(M + (size_t)r * nc, sizeof(float), (size_t)nc, f) != (size_t)nc) {
            NRT_LOGE("truncated at round %d", r); rounds = r; break;
        }
    }
    fclose(f);

    stat_t *st = malloc((size_t)nc * sizeof(stat_t));
    long rejected = 0;
    for (long i = 0; i < nc; i++) {
        stat_t *s = &st[i];
        memset(s, 0, sizeof(*s));
        s->idx = (int)i;
        s->addr = addrs[i];
        float mn = 1e30f, mx = -1e30f;
        int bad = 0;
        /* int32 模式：血量实体是 3105960 这种整数，合理区间 0..HP_MAX。
           float 模式：归一化血量 0..1.05。 */
        float vlo = g_i32 ? 0.0f : -0.001f;
        float vhi = g_i32 ? 4000000.0f : 1.05f;
        for (int r = 0; r < rounds; r++) {
            float v = M[(size_t)r * nc + i];
            /* 1e9 是读取失败的哨兵；超出合理区间的是别的类型被重新解释。 */
            if (v >= 1e29f || v < vlo || v > vhi) { bad = 1; break; }
            if (v < mn) mn = v;
            if (v > mx) mx = v;
        }
        if (bad) { rejected++; s->score = -1e30f; continue; }
        s->v0 = M[i];
        s->vmin = mn; s->vmax = mx;
        for (int r = 1; r < rounds; r++) {
            float a = M[(size_t)(r - 1) * nc + i], b = M[(size_t)r * nc + i];
            if (a >= 1e29f || b >= 1e29f) continue;
            float d = a - b;
            if (d > min_drop) { s->ndrop++; s->drop_sum += d; if (d > s->max_drop) s->max_drop = d; }
            else if (d < -min_drop) s->nrise++;
            else s->nflat++;
        }
        /* 打分：血量型 = 大部分时间平、偶发下降、**一次都不上升**。
           之前被 0<->1 布尔开关骗过（每次翻转都算一次大降），所以：
           上升直接判死；平局比例为主项；单次跌幅上限按血量量级给。 */
        int total = s->ndrop + s->nrise + s->nflat;
        float flat_r = total ? (float)s->nflat / total : 0;
        float max_single = g_i32 ? 800000.0f : 0.35f;   /* 一次挨打不会掉掉 1/4 血 */
        float min_span   = g_i32 ? 20000.0f  : 0.02f;
        float norm       = g_i32 ? 1000000.0f : 1.0f;
        if (s->nrise > 0) { s->score = -1e6f - s->nrise; continue; }
        if (s->ndrop == 0) { s->score = -1e5f; continue; }
        if (s->max_drop > max_single) { s->score = -1e4f; continue; }
        if (s->vmax - s->vmin < min_span) { s->score = -1e3f; continue; }
        s->score = flat_r * 10.0f + (s->drop_sum / norm) * 20.0f
                 + (s->max_drop / norm) * 6.0f;
    }
    qsort(st, (size_t)nc, sizeof(stat_t), cmp_score);

    int shown = topn < nc ? topn : (int)nc;
    printf("{\"addrs\":%ld,\"rounds\":%d,\"top\":[", nc, rounds);
    for (int i = 0; i < shown; i++)
        printf("%s{\"i\":%d,\"addr\":\"0x%llx\",\"v0\":%.5f,\"min\":%.5f,\"max\":%.5f,"
               "\"ndrop\":%d,\"rise\":%d,\"flat\":%d,\"dsum\":%.4f,\"dmax\":%.4f,"
               "\"score\":%.3f}",
               i ? "," : "", st[i].idx, (unsigned long long)st[i].addr,
               st[i].v0, st[i].vmin, st[i].vmax,
               st[i].ndrop, st[i].nrise, st[i].nflat, st[i].drop_sum,
               st[i].max_drop, st[i].score);
    printf("]}");
    putchar(10);
    free(addrs); free(st); free(M); free(T);
    return 0;
}


/* ---------------- --drop：两次快照差分 ----------------
 * 判据极强，专治「候选几百万」：
 *   ① 快照 A 的值 v_a 与快照 B 的值 v_b 都落在 [vlo,vhi]（血量实体不可能超出）
 *   ② 下降量 v_a - v_b ∈ [dmin,dmax]（挨一套打掉 1 万~250 万，不会掉个位数）
 *   ③ 其它一切（上升、不变、溢出、越界）全部丢弃
 * 这样跑一次就能把 500 万候选砍到个位数。
 */
static int do_drop(int pid) {
    uint8_t *buf = malloc(PAGE_SZ);
    float *va = malloc((size_t)MAX_CAND * sizeof(float));
    uint64_t *aa = malloc((size_t)MAX_CAND * sizeof(uint64_t));
    float *vb = malloc((size_t)MAX_CAND * sizeof(float));
    if (!buf || !va || !aa || !vb) { NRT_LOGE("malloc failed"); return 2; }

    /* --- 快照 A --- */
    long na = 0;
    double t0 = now_ms();
    for (int s = 0; s < g_nseg && na < MAX_CAND; s++) {
        for (uint64_t a = g_segs[s].lo; a < g_segs[s].hi && na < MAX_CAND; a += PAGE_SZ) {
            size_t want = PAGE_SZ;
            if (a + want > g_segs[s].hi) want = g_segs[s].hi - a;
            ssize_t got = vm_read(pid, a, buf, want);
            if (got <= 0) continue;
            for (size_t o = 0; o + 4 <= (size_t)got; o += 4) {
                float v;
                if (g_i32) {
                    int32_t iv;
                    memcpy(&iv, buf + o, 4);
                    if (iv < g_vlo || iv > g_vhi) continue;
                    v = (float)iv;
                } else {
                    memcpy(&v, buf + o, 4);
                    if (!(v == v) || v < g_flo || v > g_fhi) continue;
                }
                if (na >= MAX_CAND) break;
                aa[na] = a + o;
                va[na] = v;
                na++;
            }
            throttle_tick(want);
        }
    }
    NRT_LOGI("[drop] snapshot A: %ld candidates (%.0f ms)", na, now_ms() - t0);
    if (na == 0) { NRT_LOGE("no candidates in [%ld,%ld]", g_vlo, g_vhi); return 0; }

    /* --- 等 PC 侧打这一套 --- */
    NRT_LOGI("[drop] waiting %d ms for the fight...", g_gap_ms);
    usleep((useconds_t)g_gap_ms * 1000);

    /* --- 快照 B + 差分 --- */
    long hits = 0;
    t0 = now_ms();
    for (long i = 0; i < na; i++) {
        uint64_t page = aa[i] & ~(uint64_t)(PAGE_SZ - 1);
        size_t off = (size_t)(aa[i] - page);
        if (vm_read(pid, page, buf, PAGE_SZ) <= (ssize_t)(off + 4)) continue;
        float v;
        if (g_i32) {
            int32_t iv;
            memcpy(&iv, buf + off, 4);
            if (iv < g_vlo || iv > g_vhi) continue;
            v = (float)iv;
        } else {
            memcpy(&v, buf + off, 4);
            if (!(v == v) || v < g_flo || v > g_fhi) continue;
        }
        double d = (double)va[i] - (double)v;
        if (g_i32) {
            long di = (long)d;
            if (di < g_dmin || di > g_dmax) continue;
        } else if (d < g_dminf || d > g_dmaxf) continue;
        vb[hits] = v;
        aa[hits] = aa[i];
        va[hits] = va[i];
        hits++;
    }
    NRT_LOGI("[drop] %ld addresses dropped by [%ld,%ld] (%.0f ms)",
             hits, g_dmin, g_dmax, now_ms() - t0);

    long shown = hits < 40 ? hits : 40;
    printf("{\"hits\":%ld,\"shown\":%ld,\"top\":[", hits, shown);
    for (long i = 0; i < shown; i++)
        printf("%s{\"addr\":\"0x%llx\",\"a\":%.6f,\"b\":%.6f}",
               i ? "," : "", (unsigned long long)aa[i], va[i], vb[i]);
    printf("]}");
    putchar(10);
    free(buf); free(va); free(aa); free(vb);
    return 0;
}


/* ---------------- --near-anchor：只在锚点邻域差分 ----------------
 * 血量对象几乎总是成对布局： struct { int32 max_hp; int32 cur_hp; }
 * 所以「当前血量」就躺在「满血常数」的 ±span 字节内。
 * 先找所有 == anchor 的地址（几千个），把它们展开成一小组邻域地址（几万个），
 * 再做两次快照差分。候选从 600 万降到 3 万，且判据更硬。
 */
static int do_near(int pid) {
    uint8_t *buf = malloc(PAGE_SZ);
    uint64_t *anch = malloc((size_t)MAX_CAND * sizeof(uint64_t));
    uint64_t *near = malloc((size_t)MAX_CAND * sizeof(uint64_t));
    float *va = malloc((size_t)MAX_CAND * sizeof(float));
    float *vb = malloc((size_t)MAX_CAND * sizeof(float));
    if (!buf || !anch || !near || !va || !vb) { NRT_LOGE("malloc failed"); return 2; }

    long nan = 0;
    double t0 = now_ms();
    for (int s = 0; s < g_nseg && nan < MAX_CAND; s++) {
        for (uint64_t a = g_segs[s].lo; a < g_segs[s].hi && nan < MAX_CAND; a += PAGE_SZ) {
            size_t want = PAGE_SZ;
            if (a + want > g_segs[s].hi) want = g_segs[s].hi - a;
            ssize_t got = vm_read(pid, a, buf, want);
            if (got <= 0) continue;
            for (size_t o = 0; o + 4 <= (size_t)got; o += 4) {
                int32_t iv;
                memcpy(&iv, buf + o, 4);
                if (iv != (int32_t)g_anchor) continue;
                if (nan >= MAX_CAND) break;
                anch[nan++] = a + o;
            }
        }
    }
    NRT_LOGI("[near] anchors == %ld : %ld (%.0f ms)", g_anchor, nan, now_ms() - t0);
    if (!nan) { NRT_LOGE("no anchors"); return 0; }

    /* 展开邻域，去重（锚点常成簇，重复很多） */
    long nn = 0;
    for (long i = 0; i < nan; i++) {
        for (int d = -g_span; d <= g_span; d += 4) {
            uint64_t v = (anch[i] & ~(uint64_t)3) + (int64_t)d;
            if ((int64_t)v < 4) continue;
            int dup = 0;
            for (long k = nn - 1; k >= 0 && k > nn - 24; k--)
                if (near[k] == v) { dup = 1; break; }
            if (dup) continue;
            if (nn >= MAX_CAND) break;
            near[nn++] = v;
        }
    }
    NRT_LOGI("[near] neighborhood addresses: %ld", nn);

    /* A */
    long na = 0;
    for (long i = 0; i < nn; i++) {
        int32_t iv;
        if (vm_read(pid, near[i], &iv, 4) != 4) continue;
        if (iv < g_vlo || iv > g_vhi) continue;
        near[na] = near[i];
        va[na] = (float)iv;
        na++;
    }
    NRT_LOGI("[near] in-range A: %ld", na);

    NRT_LOGI("[near] waiting %d ms...", g_gap_ms);
    usleep((useconds_t)g_gap_ms * 1000);

    long hits = 0;
    for (long i = 0; i < na; i++) {
        int32_t iv;
        if (vm_read(pid, near[i], &iv, 4) != 4) continue;
        if (iv < g_vlo || iv > g_vhi) continue;
        long d = (long)va[i] - (long)iv;
        if (d < g_dmin || d > g_dmax) continue;
        vb[hits] = (float)iv;
        near[hits] = near[i];
        va[hits] = va[i];
        hits++;
    }
    NRT_LOGI("[near] %ld dropped by [%ld,%ld]", hits, g_dmin, g_dmax);

    long shown = hits < 60 ? hits : 60;
    printf("{\"anchors\":%ld,\"hits\":%ld,\"top\":[", nan, hits);
    for (long i = 0; i < shown; i++)
        printf("%s{\"addr\":\"0x%llx\",\"a\":%ld,\"b\":%ld}",
               i ? "," : "", (unsigned long long)near[i], (long)va[i], (long)vb[i]);
    printf("]}");
    putchar(10);
    free(buf); free(anch); free(near); free(va); free(vb);
    return 0;
}

/* ---------------- --pair：按「当前值/最大值」结构成对扫描 ----------------
 *
 * 为什么需要这个：血量量纲始终没定下来（float 归一化、double 归一化、
 * 原始值 3105960 的 float、int32 常量池，四条路全被证伪）。但有一点是确定的：
 * 血量在内存里必然是一对「当前值 / 最大值」，两个 4 字节挨着放。
 * 所以把「值域约束」换成「结构约束」：不看单个值到底是多少，只看相邻两个
 * 4 字节能不能构成合法的一对。这一条与量纲完全无关，绕开「不知道量纲」的死结。
 *
 *   nrthunt --pid N --pair --ratio 0.806,0.814 --sample 6 --hz 10 \
 *           --out /data/local/tmp/hp.bin [--throttle-ms 6] [--chunk-mb 8]
 *
 * --ratio 默认 0.30,0.99（只要求「不是满血、还剩三成以上」）。
 * 输出格式与 --sample 完全一致：
 *   u32 magic + u32 count + u32 rounds + u32 hz
 *   count x u64 地址表（存 A，即「当前值」的位置）
 *   per round: u64 t + count x f32（写的是比例 cur/max，天然无量纲）
 * hz 字段写 hz 的整数值 = 等价于 float 类型标记（不置 0x80000000 / 0x40000000），
 * 下游 --refine / --refine-rel / --watch / --analyze 因此按 float 解读采样值。
 * 注意：这里不能写 IEEE754 位型（10.0f = 0x41200000），因为 bit30 会被现有的
 * f64 标记判据 (hdr[3] & 0x40000000) 命中，整条 refine 链会按 double 读而全废。
 */

/* int32 对：1 <= cur <= max <= 2e7，且 cur/max 落在比例窗内 */
static int pair_i32_ok(int32_t v1, int32_t v2, double lo, double hi) {
    if (v1 < 1 || v1 > v2 || v2 > 20000000) return 0;
    double r = (double)v1 / (double)v2;
    return r >= lo && r <= hi;
}

/* float 对：两个都 > 0、cur 不超过 max（留 1e-4 浮点容差）、比例落在窗内。
   NaN 会被 "!(f1 > 0)" 直接挡掉。 */
static int pair_f32_ok(float f1, float f2, double lo, double hi) {
    if (!(f1 > 0.0f) || !(f2 > 0.0f)) return 0;
    if ((double)f1 > (double)f2 * 1.0001) return 0;
    double r = (double)f1 / (double)f2;
    return r >= lo && r <= hi;
}

/* double 对：两个都 > 0、都不超过 1e12、cur 不超过 max（1e-4 容差）、比例落在窗内。
   上界 1e12 只是把指数随机的垃圾 double 挡掉（否则随机指数也能凑出 0.3~0.99）。 */
static int pair_f64_ok(double d1, double d2, double lo, double hi) {
    if (!(d1 > 0.0) || !(d2 > 0.0)) return 0;
    if (d1 > 1e12 || d2 > 1e12) return 0;
    if (d1 > d2 * 1.0001) return 0;
    double r = d1 / d2;
    return r >= lo && r <= hi;
}

#define PAIR_KIND_I32 0
#define PAIR_KIND_F32 1
#define PAIR_KIND_F64 2

/* --pair-max：把配对里的第二个值（max）限制在窗口内。不给参数时恒真，
   行为与之前完全一致。kind 决定按 int32 / float / double 解读第二值。 */
static double pair_max_val(const uint8_t *raw, int kind, int stride) {
    if (kind == PAIR_KIND_I32) {
        int32_t v2; memcpy(&v2, raw + stride, 4); return (double)v2;
    }
    if (kind == PAIR_KIND_F32) {
        float f2; memcpy(&f2, raw + stride, 4); return (double)f2;
    }
    double d2; memcpy(&d2, raw + stride, 8); return d2;
}

static int pair_max_ok(const uint8_t *raw, int kind, int stride) {
    if (!g_pmax_set) return 1;
    double m = pair_max_val(raw, kind, stride);
    return m >= g_pmax_lo && m <= g_pmax_hi;
}

/* ---- max 值分布摘要 ----
 * 目的：候选太多时先看命中对的「第二个值」聚集在什么量级，
 * 再据此决定 --pair-max 窗口（比如满血 3105960 应该能看到 peak 落在 ~3.1e6）。
 *
 * 分箱完全用二进制指数做，不碰 log10/pow：build.sh 是 `-static` 且没有 -lm，
 * 引入 libm 符号会直接链接失败（实测 ld.lld: undefined symbol: log10）。
 * 每格 = 1/16 个二进制指数（约 4.4% 相对宽度，格内插值后误差 <1%），
 * 足够把满血 3105960 和邻居区分开。覆盖 2^-64 ~ 2^64。
 */
#define PMAX_HB    2048
#define PMAX_E0    (-64)          /* bin 0 对应的二进制指数下界 */
#define PMAX_PER   16             /* 每个二进制指数切几格 */

static long   *pm_hist = NULL;    /* do_pair 内分配，长度 PMAX_HB */
static double *pm_sum  = NULL;    /* 每格的值累加，用于把 peak 还原成真实均值 */
static double  pm_hi = 0.0;       /* 观察到的最大 max 值 */
static double  pm_lo = 0.0;       /* 观察到的最小 max 值 */

/* 把值映射成 bin 索引；非正/非有限值返回 -1 */
static int pm_bin(double m) {
    if (!(m > 0.0) || !(m < 1e300)) return -1;
    uint64_t bits;
    memcpy(&bits, &m, 8);
    int e2 = (int)((bits >> 52) & 0x7FFu) - 1023;
    uint64_t mf = bits & 0xFFFFFFFFFFFFFULL;
    int j = (int)(mf >> (52 - 4));    /* 尾数高 4 位：0..15（16 格/octave） */
    int b = (e2 - PMAX_E0) * PMAX_PER + j;
    if (b < 0) b = 0;
    if (b >= PMAX_HB) b = PMAX_HB - 1;
    return b;
}

/* bin 内取位置 frac∈[0,1] 的数值：v = 2^e2 * (1 + (j+frac)/PER) */
static double pm_bin_v(int b, double frac) {
    if (b < 0) b = 0;
    if (b >= PMAX_HB) b = PMAX_HB - 1;
    int e2 = b / PMAX_PER + PMAX_E0;
    int j  = b % PMAX_PER;
    if (e2 < -1022) e2 = -1022;
    if (e2 > 1023) e2 = 1023;
    uint64_t bits = (uint64_t)(e2 + 1023) << 52;
    double p2;
    memcpy(&p2, &bits, 8);
    return p2 * (1.0 + ((double)j + frac) / (double)PMAX_PER);
}

/* bin 的代表值：区间内按尾数线性中点 */
static double pm_bin_val(int b) { return pm_bin_v(b, 0.5); }

static void pm_add(double m) {
    int b = pm_bin(m);
    if (b < 0 || !pm_hist) return;
    pm_hist[b]++;
    if (pm_sum) pm_sum[b] += m;
    if (pm_hi == 0.0 || m > pm_hi) pm_hi = m;
    if (pm_lo == 0.0 || m < pm_lo) pm_lo = m;
}

/* 返回 q 分位（0..1）处的 max 值，bin 内按尾数线性插值；结果夹到 [pm_lo, pm_hi] */
static double pm_pct(double q) {
    if (!pm_hist) return 0.0;
    long tot = 0;
    for (int i = 0; i < PMAX_HB; i++) tot += pm_hist[i];
    if (tot <= 0) return 0.0;
    double need = q * (double)tot;
    if (need < 1.0) need = 1.0;
    long acc = 0;
    for (int i = 0; i < PMAX_HB; i++) {
        long c = pm_hist[i];
        if (c > 0 && (double)acc + (double)c >= need) {
            double frac = (need - (double)acc) / (double)c;
            if (frac < 0.0) frac = 0.0;
            if (frac > 1.0) frac = 1.0;
            /* 格内按尾数线性插值 */
            double v = pm_bin_v(i, frac);
            if (v < pm_lo) v = pm_lo;
            if (v > pm_hi) v = pm_hi;
            return v;
        }
        acc += c;
    }
    return pm_hi;
}

/* 返回出现次数最多的 bin 代表值；*cnt 带回该 bin 的计数。
   若开了 pm_sum，则返回该 bin 内真实值的均值（比格中点精确得多）。 */
static double pm_peak(long *cnt) {
    if (cnt) *cnt = 0;
    if (!pm_hist) return 0.0;
    int pb = -1; long pc = 0;
    for (int i = 0; i < PMAX_HB; i++)
        if (pm_hist[i] > pc) { pc = pm_hist[i]; pb = i; }
    if (cnt) *cnt = pc;
    if (pb < 0) return 0.0;
    if (pm_sum && pc > 0) return pm_sum[pb] / (double)pc;   /* 格内真实均值 */
    return pm_bin_val(pb);
}

static void pm_reset(void) {
    if (pm_hist) memset(pm_hist, 0, (size_t)PMAX_HB * sizeof(long));
    if (pm_sum)  memset(pm_sum,  0, (size_t)PMAX_HB * sizeof(double));
    pm_hi = 0.0;
    pm_lo = 0.0;
}

/* 从 raw（长度 >= stride + 8）里按类型取值并判对 */
static int pair_check(const uint8_t *raw, int kind, int stride, double lo, double hi) {
    if (kind == PAIR_KIND_I32) {
        int32_t v1, v2;
        memcpy(&v1, raw, 4);
        memcpy(&v2, raw + stride, 4);
        return pair_i32_ok(v1, v2, lo, hi) && pair_max_ok(raw, kind, stride);
    }
    if (kind == PAIR_KIND_F32) {
        float f1, f2;
        memcpy(&f1, raw, 4);
        memcpy(&f2, raw + stride, 4);
        return pair_f32_ok(f1, f2, lo, hi) && pair_max_ok(raw, kind, stride);
    }
    double d1, d2;
    memcpy(&d1, raw, 8);
    memcpy(&d2, raw + stride, 8);
    return pair_f64_ok(d1, d2, lo, hi) && pair_max_ok(raw, kind, stride);
}

/* 取一对值算比例；任何异常（读失败/结构已变/NaN）返回 1e9 哨兵 */
static float pair_ratio(const uint8_t *raw, int kind, int stride) {
    double r = 0.0;
    if (kind == PAIR_KIND_I32) {
        int32_t v1, v2;
        memcpy(&v1, raw, 4);
        memcpy(&v2, raw + stride, 4);
        if (v2 <= 0) return 1e9f;
        r = (double)v1 / (double)v2;
    } else if (kind == PAIR_KIND_F32) {
        float f1, f2;
        memcpy(&f1, raw, 4);
        memcpy(&f2, raw + stride, 4);
        if (!(f1 > 0.0f) || !(f2 > 0.0f)) return 1e9f;
        r = (double)f1 / (double)f2;
    } else {
        double d1, d2;
        memcpy(&d1, raw, 8);
        memcpy(&d2, raw + stride, 8);
        if (!(d1 > 0.0) || !(d2 > 0.0)) return 1e9f;
        r = d1 / d2;
    }
    /* 比例跑出 [0,2] 说明结构已经变了，同样算废 */
    if (!(r == r) || r < 0.0 || r > 2.0) return 1e9f;
    return (float)r;
}

static int do_pair(int pid, double secs, double hz, double rlo, double rhi,
                   const char *out) {
    if (!out) { NRT_LOGE("--pair needs --out FILE"); return 1; }
    /* 全扫 2GB 必须让出 CPU，否则游戏主线程抢不到时间片就 ANR。
       用户没显式给 --throttle-ms 时给一个温和的默认值。 */
    if (g_throttle_ms <= 0) g_throttle_ms = 6;
    if (g_chunk_mb  <= 0) g_chunk_mb  = 8;

    int stride = g_stride;
    if (stride < 4 || stride > 4096) stride = 4;
    int width = g_pf64 ? 8 : 4;          /* 每个值占几字节 */

    size_t pg = PAGE_SZ + (size_t)stride + 8;   /* 多读：页尾的 A 也能看到 A+stride+width */
    uint8_t  *buf   = malloc(pg);
    uint64_t *addrs = malloc((size_t)MAX_CAND * sizeof(uint64_t));
    uint8_t  *kind  = malloc((size_t)MAX_CAND);
    if (!pm_hist) pm_hist = malloc((size_t)PMAX_HB * sizeof(long));
    if (!pm_sum)  pm_sum  = malloc((size_t)PMAX_HB * sizeof(double));
    if (!buf || !addrs || !kind || !pm_hist || !pm_sum) {
        NRT_LOGE("malloc failed"); return 2;
    }
    pm_reset();

    /* ---- 第一遍：结构约束收 A（步进固定 4 字节，不按 stride 滑） ---- */
    long nc = 0;
    int truncated = 0;
    long n_kind[3] = {0, 0, 0};
    double t0 = now_ms();
    size_t need = (size_t)stride + (size_t)width;
    for (int s = 0; s < g_nseg && !truncated; s++) {
        for (uint64_t a = g_segs[s].lo; a < g_segs[s].hi; a += PAGE_SZ) {
            if (truncated) break;
            size_t want = pg;
            if (a + want > g_segs[s].hi) want = (size_t)(g_segs[s].hi - a);
            if (want < need) break;              /* 段尾凑不出一对，换下一段 */
            ssize_t got = vm_read(pid, a, buf, want);
            if (got <= 0) continue;
            /* o < PAGE_SZ：页尾那几字节已经由下一页的 o=0 覆盖，避免地址重复 */
            for (size_t o = 0; o + need <= (size_t)got && o < PAGE_SZ; o += 4) {
                int k = -1;
                if (g_pf64) {
                    if (pair_check(buf + o, PAIR_KIND_F64, stride, rlo, rhi))
                        k = PAIR_KIND_F64;
                } else {
                    if (pair_check(buf + o, PAIR_KIND_I32, stride, rlo, rhi))
                        k = PAIR_KIND_I32;
                    else if (pair_check(buf + o, PAIR_KIND_F32, stride, rlo, rhi))
                        k = PAIR_KIND_F32;
                }
                if (k < 0) continue;
                if (nc >= MAX_CAND) { truncated = 1; break; }
                addrs[nc] = a + o;
                kind[nc]  = (uint8_t)k;
                n_kind[k]++;
                pm_add(pair_max_val(buf + o, k, stride));   /* max 值分布 */
                nc++;
            }
            throttle_tick(want);
        }
    }
    NRT_LOGI("[pair] %ld addresses = (cur,max) with ratio in [%.4f,%.4f] "
             "stride=%d type=%s (i32=%ld f32=%ld f64=%ld, %.0f ms, throttle=%dms/%dMB)",
             nc, rlo, rhi, stride, g_pf64 ? "f64" : "i32|f32",
             n_kind[0], n_kind[1], n_kind[2], now_ms() - t0,
             g_throttle_ms, g_chunk_mb);
    /* max（第二个值）的量级分布：候选太多时用它决定 --pair-max 窗口 */
    if (nc > 0) {
        long pk_cnt = 0;
        double p50 = pm_pct(0.50), p95 = pm_pct(0.95), pk = pm_peak(&pk_cnt);
        NRT_LOGI("[pair] max_lo=%.6g max_p50=%.6g max_p95=%.6g max_max=%.6g "
                 "peak=%.6g(%ld hits)", pm_lo, p50, p95, pm_hi, pk, pk_cnt);
    }
    if (g_pmax_set)
        NRT_LOGI("[pair] --pair-max [%.6g,%.6g] applied", g_pmax_lo, g_pmax_hi);
    if (truncated)
        NRT_LOGE("[pair] CANDIDATE TABLE FULL at MAX_CAND=%d -- scan truncated; "
                 "tighten --ratio (now %.4f,%.4f) or add --pair-max and rerun",
                 MAX_CAND, rlo, rhi);
    if (nc == 0) { free(buf); free(addrs); free(kind); return 0; }

    /* ---- 采样：每轮重读 (A, A+stride)，统一写比例 ---- */
    int rounds = (int)(secs * hz);
    if (rounds < 4) rounds = 4;
    if (rounds > 2000) rounds = 2000;
    int interval = (int)(1000.0 / hz);
    uint32_t hz_u = (uint32_t)hz;
    if (hz_u > 1000) hz_u = 1000;

    int fd = open(out, O_WRONLY | O_CREAT | O_TRUNC, 0644);
    if (fd < 0) { NRT_LOGE("open %s: %s", out, strerror(errno)); return 2; }
    uint32_t hdr[4] = { MAGIC, (uint32_t)nc, (uint32_t)rounds, hz_u };
    if (write(fd, hdr, sizeof(hdr)) != (ssize_t)sizeof(hdr)) { close(fd); return 2; }
    if (write(fd, addrs, (size_t)nc * sizeof(uint64_t)) !=
        (ssize_t)((size_t)nc * sizeof(uint64_t))) { close(fd); return 2; }

    float *cur = malloc((size_t)nc * sizeof(float));
    uint8_t *raw = malloc((size_t)stride + 8);
    if (!cur || !raw) { NRT_LOGE("malloc failed"); close(fd); return 2; }
    for (int r = 0; r < rounds; r++) {
        uint64_t t = (uint64_t)now_ms();
        write(fd, &t, 8);
        for (long i = 0; i < nc; i++) {
            float ratio = 1e9f;
            if (vm_read(pid, addrs[i], raw, (size_t)stride + (size_t)width) ==
                (ssize_t)((size_t)stride + (size_t)width))
                ratio = pair_ratio(raw, kind[i], stride);
            cur[i] = ratio;
        }
        write(fd, cur, (size_t)nc * sizeof(float));
        if (r + 1 < rounds) usleep((useconds_t)interval * 1000);
    }
    close(fd);
    NRT_LOGI("[pair] %d rounds x %ld addrs -> %s", rounds, nc, out);
    free(cur); free(raw); free(buf); free(addrs); free(kind);
    return 0;
}

/* ---- 成对后处理：--refine-pair ----
 *
 * 为什么还需要这个：--refine / --refine-rel 的判据是「重新读地址 A 的原始 4 字节」，
 * 而 pair 文件里 A 存的是 int32 当前血量（或 float 当前血量），文件里记的是比例。
 * 两者量纲不同，直接喂给 --refine-rel 只会得到 v/base 恒为 0 → 全灭。
 * 所以补一个同样吃 pair 文件的收敛器（纯加法，不碰原有函数）：
 *
 *   --refine-pair IN.bin --rlo 0.60 --rhi 0.82            # 当前比例落在窗内
 *   --refine-pair IN.bin --rlo 0.85 --rhi 0.95 --rel      # 相对首轮比例的收敛（掉血后）
 *
 * 输出格式与 --sample / --pair 一致（rounds=1，值=当前比例），可继续串联。
 */
static int do_refine_pair(int pid, const char *in, double rlo, double rhi,
                          int rel, const char *out) {
    FILE *f = fopen(in, "rb");
    if (!f) { NRT_LOGE("open %s: %s", in, strerror(errno)); return 2; }
    uint32_t hdr[4];
    if (fread(hdr, 4, 4, f) != 4 || hdr[0] != MAGIC) {
        NRT_LOGE("bad file"); fclose(f); return 2;
    }
    long nc = hdr[1];
    int rounds = (int)hdr[2];
    uint64_t *addrs = malloc((size_t)nc * sizeof(uint64_t));
    float *base = malloc((size_t)nc * sizeof(float));
    if (!addrs || !base ||
        fread(addrs, sizeof(uint64_t), (size_t)nc, f) != (size_t)nc) {
        NRT_LOGE("address table truncated"); fclose(f); free(addrs); free(base); return 2;
    }
    uint64_t t0r = 0;
    if (rounds > 0) {
        if (fread(&t0r, 8, 1, f) != 1 ||
            fread(base, sizeof(float), (size_t)nc, f) != (size_t)nc) {
            NRT_LOGE("baseline truncated"); fclose(f); free(addrs); free(base); return 2;
        }
    }
    fclose(f);
    NRT_LOGI("[refine-pair] in=%ld ratio=[%.4f,%.4f] %s%s", nc, rlo, rhi,
             rel ? "relative-to-baseline" : "absolute",
             g_pmax_set ? " +pair-max" : "");

    uint64_t *keep = malloc((size_t)nc * sizeof(uint64_t));
    float *keepv = malloc((size_t)nc * sizeof(float));
    int stride = g_stride;
    if (stride < 4 || stride > 4096) stride = 4;
    int width = g_pf64 ? 8 : 4;
    uint8_t *raw = malloc((size_t)stride + 8);
    if (!keep || !keepv || !raw) { free(addrs); free(base); free(keep); free(keepv); free(raw); return 2; }
    long nk = 0;
    for (long i = 0; i < nc; i++) {
        if (vm_read(pid, addrs[i], raw, (size_t)stride + (size_t)width) !=
            (ssize_t)((size_t)stride + (size_t)width)) continue;
        int kind = -1;
        if (g_pf64) {
            if (pair_check(raw, PAIR_KIND_F64, stride, 0.0, 2.0)) kind = PAIR_KIND_F64;
        } else if (pair_check(raw, PAIR_KIND_I32, stride, 0.0, 2.0)) {
            kind = PAIR_KIND_I32;
        } else if (pair_check(raw, PAIR_KIND_F32, stride, 0.0, 2.0)) {
            kind = PAIR_KIND_F32;
        }
        if (kind < 0) continue;
        float ratio = pair_ratio(raw, kind, stride);
        if (ratio >= 1e8f) continue;
        double cmp = ratio;
        if (rel) {
            double b = base[i];
            if (!(b == b) || b <= 0.0 || b > 2.0) continue;
            cmp = (double)ratio / b;
        }
        if (cmp < rlo || cmp > rhi) continue;
        keep[nk] = addrs[i];
        keepv[nk] = ratio;
        nk++;
    }
    free(addrs); free(base); free(raw);
    NRT_LOGI("[refine-pair] %ld -> %ld survived", nc, nk);
    if (out) {
        FILE *g = fopen(out, "wb");
        if (!g) { NRT_LOGE("open %s", out); free(keep); free(keepv); return 2; }
        uint32_t oh[4] = { MAGIC, (uint32_t)nk, 1u, hdr[3] };
        fwrite(oh, 4, 4, g);
        if (nk) fwrite(keep, sizeof(uint64_t), (size_t)nk, g);
        uint64_t tt = (uint64_t)now_ms();
        fwrite(&tt, 8, 1, g);
        if (nk) fwrite(keepv, sizeof(float), (size_t)nk, g);
        fclose(g);
        NRT_LOGI("[refine-pair] wrote %s", out);
    }
    for (long i = 0; i < nk && i < 40; i++)
        printf("{\"addr\":\"0x%llx\",\"ratio\":%.5f}%s",
               (unsigned long long)keep[i], keepv[i], i + 1 == nk ? "" : ",");
    if (nk) putchar(10);
    free(keep); free(keepv);
    return 0;
}

static void usage(void) {
    puts("usage:");
    puts("  nrthunt --pid N --probe");
    puts("  nrthunt --pid N --sample SECS --hz HZ --range LO,HI --out FILE [--all-rw]");
    puts("  nrthunt --pid N --analyze FILE [--min-drop F] [--top N]");
    puts("  nrthunt --pid N --watch A,B,C --rounds N --interval MS");
    puts("  nrthunt --pid N --refine IN.bin --lo F --hi F [--out OUT.bin]");
    puts("  nrthunt --pid N --refine-rel IN.bin --rlo F --rhi F [--out OUT.bin]");
    puts("  nrthunt --pid N --pair [--ratio LO,HI] [--stride N] [--pair-f64] [--pair-max LO,HI] --sample SECS --hz HZ --out FILE");
    puts("      pair: 收「当前值/最大值」结构对，采样值写比例 cur/max");
    puts("            --ratio 默认 0.30,0.99，例：--ratio 0.806,0.814");
    puts("            --stride 4|8|16|32 第二个值的偏移（默认 4，扫描步进恒为 4）");
    puts("            --pair-f64 两个值按 8 字节 double 读（Lua5.3 number）");
    puts("            --pair-max LO,HI 只收第二个值（max）落在 [LO,HI] 内的对");
    puts("                             例：--pair-max 3000000,3200000，不给=不限制");
    puts("            日志会打印 max_lo/max_p50/max_p95/max_max/peak 供你选窗口");
    puts("  nrthunt --pid N --refine-pair IN.bin --rlo F --rhi F [--rel] [--out OUT.bin]");
    puts("      pair 专用收敛：按当前比例（--rel 时按相对首轮比例的比）筛选");
}

/* watch 复用：直接读一批地址打时间线 */
static int do_watch(int pid, const char *list, int rounds, int interval_ms) {
    uint64_t addrs[128];
    int n = 0;
    const char *p = list;
    while (*p && n < 128) {
        char *end = NULL;
        uint64_t a = strtoull(p, &end, 16);
        if (end == p) break;
        addrs[n++] = a;
        p = end;
        while (*p == ',' || *p == ' ') p++;
    }
    if (!n) return 2;
    for (int r = 0; r < rounds; r++) {
        printf("{\"t\":%.0f,\"v\":[", now_ms());
        for (int i = 0; i < n; i++) {
            float v = 1e9f;
            if (g_i32) {
                int32_t iv;
                if (vm_read(pid, addrs[i], &iv, 4) == 4) v = (float)iv;
            } else {
                if (vm_read(pid, addrs[i], &v, 4) != 4) v = 1e9f;
            }
            if (!(v == v) || v > 1e30f || v < -1e30f) v = 1e9f;
            printf("%s%.6f", i ? "," : "", v);
        }
        printf("]}");
        putchar(10);
        if (r + 1 < rounds) usleep((useconds_t)interval_ms * 1000);
    }
    return 0;
}

int main(int argc, char **argv) {
    int pid = 0, probe = 0, all_rw = 0, topn = 30, rounds = 8, interval = 500;
    double secs = 6.0, hz = 10.0;
    float lo = 0.0f, hi = 1.0f, min_drop = 0.004f;
    const char *out = NULL, *an = NULL, *watch = NULL, *refine_in = NULL, *refine_rel = NULL;
    const char *refine_pair = NULL;
    int rel = 0;
    float rlo = 0.0f, rhi = 1e9f;
    setvbuf(stdout, NULL, _IOLBF, 0);
    setvbuf(stderr, NULL, _IONBF, 0);

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--probe")) probe = 1;
        else if (!strcmp(argv[i], "--all-rw")) all_rw = 1;
        else if (!strcmp(argv[i], "--sample") && i + 1 < argc) secs = atof(argv[++i]);
        else if (!strcmp(argv[i], "--hz") && i + 1 < argc) hz = atof(argv[++i]);
        else if (!strcmp(argv[i], "--i32")) { g_i32 = 1; if (g_vhi <= 1) { g_vlo = 1000; g_vhi = 3200000; } }
        else if (!strcmp(argv[i], "--f64")) { g_f64 = 1; if (hi >= 1.0f && lo <= 0.0f) { lo = 0.0f; hi = 1.0f; } }
        else if (!strcmp(argv[i], "--drop")) g_drop = 1;
        else if (!strcmp(argv[i], "--near-anchor") && i + 1 < argc) { g_near = 1; g_anchor = atol(argv[++i]); g_i32 = 1; }
        else if (!strcmp(argv[i], "--span") && i + 1 < argc) g_span = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--throttle-ms") && i + 1 < argc) g_throttle_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--chunk-mb") && i + 1 < argc) g_chunk_mb = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--gap-ms") && i + 1 < argc) g_gap_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--dmin") && i + 1 < argc) { g_dmin = atol(argv[++i]); g_dminf = atof(argv[i]); g_dmin_set = 1; }
        else if (!strcmp(argv[i], "--dmax") && i + 1 < argc) { g_dmax = atol(argv[++i]); g_dmaxf = atof(argv[i]); g_dmax_set = 1; }
        else if (!strcmp(argv[i], "--vlo") && i + 1 < argc) { g_vlo = atol(argv[++i]); g_flo = atof(argv[i]); }
        else if (!strcmp(argv[i], "--vhi") && i + 1 < argc) { g_vhi = atol(argv[++i]); g_fhi = atof(argv[i]); }
        else if (!strcmp(argv[i], "--exact") && i + 1 < argc) { g_exact = atol(argv[++i]); g_i32 = 1; }
        else if (!strcmp(argv[i], "--pair")) g_pair = 1;
        else if (!strcmp(argv[i], "--pair-f64")) g_pf64 = 1;
        else if (!strcmp(argv[i], "--pair-max") && i + 1 < argc) {
            if (sscanf(argv[++i], "%lf,%lf", &g_pmax_lo, &g_pmax_hi) != 2) {
                NRT_LOGE("--pair-max wants LO,HI (e.g. 3000000,3200000)");
                usage(); return 1;
            }
            if (g_pmax_lo > g_pmax_hi) {
                double t_ = g_pmax_lo; g_pmax_lo = g_pmax_hi; g_pmax_hi = t_;
            }
            g_pmax_set = 1;
        }
        else if (!strcmp(argv[i], "--stride") && i + 1 < argc) {
            g_stride = atoi(argv[++i]);
            if (g_stride < 4) g_stride = 4;
            g_stride &= ~3;                  /* 对齐到 4 字节，避免半字读 */
        }
        else if (!strcmp(argv[i], "--ratio") && i + 1 < argc) {
            if (sscanf(argv[++i], "%lf,%lf", &g_prlo, &g_prhi) != 2) {
                NRT_LOGE("--ratio wants LO,HI (e.g. 0.806,0.814)");
                usage(); return 1;
            }
            if (g_prlo > g_prhi) { double t_ = g_prlo; g_prlo = g_prhi; g_prhi = t_; }
        }
        else if (!strcmp(argv[i], "--refine-pair") && i + 1 < argc) refine_pair = argv[++i];
        else if (!strcmp(argv[i], "--rel")) rel = 1;
        else if (!strcmp(argv[i], "--range") && i + 1 < argc) {
            if (sscanf(argv[++i], "%f,%f", &lo, &hi) != 2) { usage(); return 1; }
        }
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out = argv[++i];
        else if (!strcmp(argv[i], "--analyze") && i + 1 < argc) an = argv[++i];
        else if (!strcmp(argv[i], "--min-drop") && i + 1 < argc) min_drop = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--top") && i + 1 < argc) topn = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--watch") && i + 1 < argc) watch = argv[++i];
        else if (!strcmp(argv[i], "--refine") && i + 1 < argc) refine_in = argv[++i];
        else if (!strcmp(argv[i], "--lo") && i + 1 < argc) lo = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--refine-rel") && i + 1 < argc) refine_rel = argv[++i];
        else if (!strcmp(argv[i], "--rlo") && i + 1 < argc) rlo = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--rhi") && i + 1 < argc) rhi = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--hi") && i + 1 < argc) hi = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--rounds") && i + 1 < argc) rounds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--interval") && i + 1 < argc) interval = atoi(argv[++i]);
        else { usage(); return 1; }
    }

    if (an) return do_analyze(pid, an, min_drop, topn);
    if (refine_pair) return do_refine_pair(pid, refine_pair, rlo, rhi, rel, out);
    if (refine_in) return do_refine(pid, refine_in, lo, hi, out);
    if (refine_rel) return do_refine_rel(pid, refine_rel, rlo, rhi, out);
    if (!pid) { usage(); return 1; }
    if (load_maps(pid, !all_rw) < 0) return 2;
    if (probe) return do_probe();
    if (g_pair) return do_pair(pid, secs, hz, g_prlo, g_prhi, out);
    if (watch) return do_watch(pid, watch, rounds, interval);
    if (g_drop) return do_drop(pid);
    if (g_near) return do_near(pid);
    if (!out) { usage(); return 1; }
    return do_sample(pid, secs, hz, lo, hi, out);
}
