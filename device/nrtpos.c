#define _GNU_SOURCE
/*
 * nrtpos.c -- 用「移动前后差分」在游戏进程内存里定位角色的 Vector3 坐标
 *
 * 思路：
 *   Unity 里角色的位置是 Transform.m_LocalPosition / position，本质是 3 个连续
 *   float (x, y, z)。角色在地面移动时 x/z 会变、y 基本不变。所以：
 *     1) 存一份全 rw 段快照（每 4KB 页算 FNV-1a hash）
 *     2) 等 gap_ms（这期间外部下发 move 指令）
 *     3) 再存一份，找出 hash 变化的页
 *     4) 只在变页里遍历 4 字节对齐位置，读前后各 3 个 float，筛选：
 *          |y1-y0| < y_tol            （高度不变）
 *          |x1-x0| + |z1-z0| > min_d  （水平位移足够）
 *          三值都在 [-lim, lim] 内     （像世界坐标）
 *     5) 按水平位移排序输出
 *
 * 用法：
 *   nrtpos --pid 5743 --gap-ms 2000
 *     启动后立刻在另一个终端执行：
 *       nrtctl move 2       （向东走）
 *     2 秒后输出候选地址。
 *
 *   nrtpos --pid 5743 --watch 0x7ee1a0b2c3d0,0x7ee1a0b2c3e8
 *     反复读这些地址的三元组，用于确认「走动时变大、停下不变」。
 *
 * 注意：本工具只读，不写进程内存。
 */

#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <time.h>
#include <sys/uio.h>

#include "common/nrt.h"

#define MAX_SEGS 40000
#define PAGE     4096

typedef struct {
    uint64_t lo, hi;
    char perm[8];
    char name[128];
} seg_t;

typedef struct {
    uint64_t addr;
    uint32_t hash;
} phash_t;

static seg_t g_segs[MAX_SEGS];
static int    g_nseg = 0;
static int    g_pid = 0;

static int load_maps(int pid) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) { NRT_LOGE("open %s: %s", path, strerror(errno)); return -1; }
    char line[1024];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAX_SEGS) {
        uint64_t lo, hi;
        char perm[8] = {0}, name[128] = {0};
        int n = sscanf(line, "%lx-%lx %7s %*s %*s %*s %127s", &lo, &hi, perm, name);
        if (n < 3) continue;
        if (perm[0] != 'r' || perm[1] != 'w') continue;   /* 只取 rw */
        /* 跳过与游戏对象无关、体积巨大的内存池，避免把游戏拖到 ANR */
        if (!name[0]) name[0] = 0;
        if (strstr(name, "dalvik-") || strstr(name, "scudo:") ||
            strstr(name, "jit-")    || strstr(name, "[stack]") ||
            strstr(name, "vdso")    || strstr(name, "vvar") ||
            strstr(name, "dev/")    || strstr(name, ".apk") ||
            strstr(name, "oat/")    || strstr(name, "art/") ||
            strstr(name, "profiler")|| strstr(name, "gralloc") ||
            strstr(name, "EGL")     || strstr(name, "audio") ||
            strstr(name, "media")   || strstr(name, "kgsl") ||
            strstr(name, "gpu")) continue;
        /* 段大小上限 256MB，更小的碎片跳过 */
        if (hi - lo < 65536 || hi - lo > (256ull << 20)) continue;
        g_segs[g_nseg].lo = lo;
        g_segs[g_nseg].hi = hi;
        snprintf(g_segs[g_nseg].perm, sizeof(g_segs[g_nseg].perm), "%s", perm);
        snprintf(g_segs[g_nseg].name, sizeof(g_segs[g_nseg].name), "%s",
                 n > 3 ? name : "[anon]");
        g_nseg++;
    }
    fclose(f);
    return g_nseg;
}

static ssize_t vm_read(int fd, uint64_t addr, void *buf, size_t len) {
    struct iovec local  = { buf, len };
    struct iovec remote = { (void *)(uintptr_t)addr, len };
    return process_vm_readv(g_pid, &local, 1, &remote, 1, 0);
}

static uint32_t fnv1a(const uint8_t *p, size_t n) {
    uint32_t h = 2166136261u;
    for (size_t i = 0; i < n; i++) { h ^= p[i]; h *= 16777619u; }
    return h;
}

/* 存快照：返回页数，out 由调用方 malloc */
static long snapshot(int fd, phash_t *out, long cap) {
    const size_t CHUNK = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CHUNK);
    if (!buf) return -1;
    long n = 0;
    for (int s = 0; s < g_nseg; s++) {
        uint64_t lo = g_segs[s].lo, hi = g_segs[s].hi;
        for (uint64_t base = lo; base < hi; ) {
            size_t want = (size_t)((hi - base) < CHUNK ? (hi - base) : CHUNK);
            ssize_t got = vm_read(fd, base, buf, want);
            if (got <= 0) { base += want; continue; }
            /* 按 4KB 页切 */
            for (ssize_t off = 0; off < got; off += PAGE) {
                size_t plen = (size_t)((got - off) < PAGE ? (got - off) : PAGE);
                if (n >= cap) { base = hi; break; }
                out[n].addr = base + (uint64_t)off;
                out[n].hash = fnv1a(buf + off, plen);
                n++;
            }
            base += (uint64_t)got;
        }
    }
    free(buf);
    return n;
}

typedef struct {
    uint64_t addr;
    float a[3], b[3];
    float dx, dy, dz, dh;
} cand_t;

static float f_at(const uint8_t *p, int i) {
    float v;
    memcpy(&v, p + i * 4, 4);
    return v;
}

static int cmp_cand(const void *x, const void *y) {
    const cand_t *a = (const cand_t *)x, *b = (const cand_t *)y;
    return (b->dh > a->dh) - (b->dh < a->dh);
}

int main(int argc, char **argv) {
    int pid = 0, gap_ms = 2000, topn = 40, watch_mode = 0;
    float y_tol = 0.35f, min_d = 0.25f, lim = 6000.0f, max_d = 60.0f;
    const char *watch_list = NULL;

    for (int i = 1; i < argc; i++) {
        if      (!strcmp(argv[i], "--pid")      && i + 1 < argc) pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--gap-ms")   && i + 1 < argc) gap_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--top")      && i + 1 < argc) topn = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--y-tol")    && i + 1 < argc) y_tol = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--min-d")    && i + 1 < argc) min_d = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--max-d")    && i + 1 < argc) max_d = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--lim")      && i + 1 < argc) lim = (float)atof(argv[++i]);
        else if (!strcmp(argv[i], "--watch")    && i + 1 < argc) { watch_list = argv[++i]; watch_mode = 1; }
        else {
            fprintf(stderr,
                "usage: nrtpos --pid N [--gap-ms N] [--top N] [--y-tol F] "
                "[--min-d F] [--lim F]\n"
                "       nrtpos --pid N --watch ADDR[,ADDR...]\n");
            return 1;
        }
    }
    if (!pid) { fprintf(stderr, "usage: nrtpos --pid N ...\n"); return 1; }
    g_pid = pid;

    if (load_maps(pid) < 0) return 2;

    char pm[64];
    snprintf(pm, sizeof(pm), "/proc/%d/mem", pid);
    int fd = open(pm, O_RDONLY);
    if (fd < 0) { NRT_LOGE("open %s: %s", pm, strerror(errno)); return 2; }

    /* ---------- watch 模式 ---------- */
    if (watch_mode) {
        uint64_t addrs[64];
        int na = 0;
        {
            char *s = strdup(watch_list), *tok, *save = NULL;
            for (tok = strtok_r(s, ",", &save); tok && na < 64;
                 tok = strtok_r(NULL, ",", &save)) {
                addrs[na++] = (uint64_t)strtoull(tok, NULL, 0);
            }
            free(s);
        }
        if (!na) { NRT_LOGE("empty --watch list"); close(fd); return 1; }
        printf("{\"watch\":[");
        for (int k = 0; k < 20; k++) {
            struct timespec ts;
            clock_gettime(CLOCK_MONOTONIC, &ts);
            long t = (long)(ts.tv_sec * 1000L + ts.tv_nsec / 1000000L);
            if (k) printf(",");
            printf("{\"t\":%ld,\"v\":[", t);
            for (int a = 0; a < na; a++) {
                uint8_t raw[12];
                if (a) printf(",");
                if (vm_read(fd, addrs[a], raw, 12) == 12)
                    printf("[%.4f,%.4f,%.4f]", f_at(raw,0), f_at(raw,1), f_at(raw,2));
                else
                    printf("null");
            }
            printf("]}");
            fflush(stdout);
            usleep(200 * 1000);
        }
        printf("]}\n");
        close(fd);
        return 0;
    }

    /* ---------- diff 模式 ---------- */
    long cap = 0;
    for (int s = 0; s < g_nseg; s++)
        cap += (long)((g_segs[s].hi - g_segs[s].lo + PAGE - 1) / PAGE);
    phash_t *A = (phash_t *)malloc(sizeof(phash_t) * (size_t)cap);
    phash_t *B = (phash_t *)malloc(sizeof(phash_t) * (size_t)cap);
    if (!A || !B) { NRT_LOGE("oom for %ld pages", cap); return 3; }

    long na = snapshot(fd, A, cap);
    NRT_LOGI("snapshot A pages=%ld (gap %d ms, move now)", na, gap_ms);
    printf("READY\n");
    fflush(stdout);
    usleep((useconds_t)gap_ms * 1000);
    long nb = snapshot(fd, B, cap);
    NRT_LOGI("snapshot B pages=%ld", nb);

    long nmin = (na < nb) ? na : nb;
    cand_t *cands = (cand_t *)malloc(sizeof(cand_t) * 400000);
    int nc = 0;
    long changed = 0;

    uint8_t pa[PAGE], pb[PAGE];
    for (long i = 0; i < nmin; i++) {
        if (A[i].addr != B[i].addr) continue;
        if (A[i].hash == B[i].hash) continue;
        changed++;
        if (!cands || nc >= 400000) continue;
        if (vm_read(fd, A[i].addr, pa, PAGE) != PAGE) continue;
        if (vm_read(fd, B[i].addr, pb, PAGE) != PAGE) continue;

        for (int off = 0; off + 16 <= PAGE; off += 4) {
            float a0 = f_at(pa, off/4), a1 = f_at(pa, off/4+1), a2 = f_at(pa, off/4+2);
            float b0 = f_at(pb, off/4), b1 = f_at(pb, off/4+1), b2 = f_at(pb, off/4+2);
            /* 排除 nan / inf / 越界 */
            if (!(a0 > -lim && a0 < lim && a1 > -lim && a1 < lim &&
                  a2 > -lim && a2 < lim && b0 > -lim && b0 < lim &&
                  b1 > -lim && b1 < lim && b2 > -lim && b2 < lim)) continue;

            float dy = b1 - a1; if (dy < 0) dy = -dy;
            float dx = b0 - a0; if (dx < 0) dx = -dx;
            float dz = b2 - a2; if (dz < 0) dz = -dz;
            if (dy > y_tol) continue;
            if (dx + dz < min_d) continue;
            if (dx + dz > max_d) continue;   /* 排除相机矩阵/网格缩放这类大跳变 */

            cand_t *c = &cands[nc++];
            c->addr = A[i].addr + (uint64_t)off;
            c->a[0]=a0; c->a[1]=a1; c->a[2]=a2;
            c->b[0]=b0; c->b[1]=b1; c->b[2]=b2;
            c->dx=dx; c->dy=dy; c->dz=dz; c->dh=dx+dz;
        }
    }

    qsort(cands, (size_t)nc, sizeof(cand_t), cmp_cand);

    printf("{\"changed_pages\":%ld,\"candidates\":%d,\"top\":[", changed, nc);
    int shown = nc < topn ? nc : topn;
    for (int i = 0; i < shown; i++) {
        cand_t *c = &cands[i];
        if (i) printf(",");
        printf("{\"addr\":\"0x%lx\",\"a\":[%.4f,%.4f,%.4f],\"b\":[%.4f,%.4f,%.4f],"
               "\"d\":[%.4f,%.4f,%.4f]}",
               c->addr, c->a[0], c->a[1], c->a[2],
               c->b[0], c->b[1], c->b[2], c->dx, c->dy, c->dz);
    }
    printf("],\"shown\":%d}\n", shown);

    free(A); free(B); free(cands);
    close(fd);
    return nc ? 0 : 4;
}
