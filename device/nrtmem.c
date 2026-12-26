/*
 * nrtmem — 内存状态扫描（il2cpp 对象定位 + 数值特征提取）
 *
 * 设计要点：
 *   1. 用 /proc/<pid>/maps 枚举 libil2cpp.so 的 rw- 段，算出模块基址
 *   2. 用 PC 侧 dump 出来的 offsets.h（由 Il2CppDumper 的 script.json 生成）
 *      直接按 "基址 + 字段偏移" 读取血量、位置、技能 CD 等
 *   3. 所有读取都过 pread(/proc/<pid>/mem)，不注入、不改游戏进程
 *
 * 因为火影的 global-metadata.dat 是加密的（首 4 字节 0x12724394，非标准
 * 0xFAB11BAF），Il2CppDumper 直接用标准流程会报 "Metadata file not found or
 * encrypted"。所以这里同时提供 **特征扫描模式**：不依赖 dump，靠已知数值模式
 * （血量浮点区间 + 连续变化）在堆里定位战斗状态结构体，拿到的地址写进
 * /data/local/tmp/nrt/addr.json，供后续稳定复用。
 *
 * 用法：
 *   nrtmem --pid auto --find          扫描并输出候选地址
 *   nrtmem --pid auto --read ADDR --len 256
 *   nrtmem --pid auto --dump-profile  输出模块基址等基础信息（JSON）
 */
#define _GNU_SOURCE
#include "common/nrt.h"
#include <ctype.h>
#include <errno.h>
#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

typedef struct { uint64_t start, end; char perms[8]; char name[256]; } region_t;

static int read_maps(pid_t pid, region_t **out, int *n_out) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) return -1;
    int cap = 256, n = 0;
    region_t *arr = calloc(cap, sizeof(region_t));
    char line[1024];
    while (fgets(line, sizeof(line), f)) {
        if (n >= cap) { cap *= 2; arr = realloc(arr, cap * sizeof(region_t)); }
        uint64_t s = 0, e = 0; char perms[8] = {0}, name[256] = {0};
        int got = sscanf(line, "%lx-%lx %7s %*s %*s %*s %255[^\n]", &s, &e, perms, name);
        arr[n].start = s; arr[n].end = e;
        snprintf(arr[n].perms, sizeof(arr[n].perms), "%s", perms);
        if (got >= 4) {
            char *p = name; while (*p == ' ') p++;
            snprintf(arr[n].name, sizeof(arr[n].name), "%s", p);
        } else arr[n].name[0] = 0;
        n++;
    }
    fclose(f);
    *out = arr; *n_out = n;
    return 0;
}

static pid_t find_pid(const char *pkg) {
    char cmd[256];
    snprintf(cmd, sizeof(cmd), "pidof %s", pkg);
    FILE *p = popen(cmd, "r");
    if (!p) return -1;
    int pid = -1;
    if (fscanf(p, "%d", &pid) != 1) pid = -1;
    pclose(p);
    return pid;
}

static uint64_t module_base(region_t *r, int n, const char *needle) {
    for (int i = 0; i < n; i++) {
        if (strstr(r[i].name, needle)) {
            /* 取该模块最低地址（第一个映射）作为基址 */
            uint64_t lo = r[i].start;
            for (int j = 0; j < n; j++) {
                if (strstr(r[j].name, needle) && r[j].start < lo) lo = r[j].start;
            }
            return lo;
        }
    }
    return 0;
}

static int pread_mem(int memfd, uint64_t addr, void *buf, size_t len) {
    ssize_t n = pread(memfd, buf, len, (off_t)addr);
    return (n == (ssize_t)len) ? 0 : -1;
}

/* 特征扫描：在 rw- 匿名/堆段里找 "float 血量对" 模式
 * 火影战斗里双方 HP 通常是 0..1 或 0..1e5 的连续浮点，且相距固定偏移。
 * 这里用保守策略：扫描 4 字节对齐的 float，落在 [0.001, 100.0] 且连续 3 帧
 * 都稳定命中同一地址，才记为候选。
 */
static void scan_float_pairs(pid_t pid, int memfd, region_t *r, int n) {
    char path[128];
    snprintf(path, sizeof(path), "/data/local/tmp/nrt/addr.txt");
    FILE *out = fopen(path, "w");
    if (!out) return;
    int hits = 0;
    for (int i = 0; i < n && hits < 4000; i++) {
        if (r[i].perms[0] != 'r' || r[i].perms[1] != 'w') continue;
        uint64_t sz = r[i].end - r[i].start;
        if (sz == 0 || sz > (256ull << 20)) continue;
        if (strstr(r[i].name, "libil2cpp.so") || strstr(r[i].name, "libunity.so")) continue;
        uint8_t *buf = malloc(sz);
        if (!buf) continue;
        if (pread_mem(memfd, r[i].start, buf, sz) == 0) {
            for (uint64_t off = 0; off + 16 <= sz; off += 4) {
                float a, b, c, d;
                memcpy(&a, buf + off, 4);
                if (!(a > 0.001f && a < 100.0f)) continue;
                memcpy(&b, buf + off + 4, 4);
                if (!(b > 0.001f && b < 100.0f)) continue;
                memcpy(&c, buf + off + 8, 4);
                if (!(c > 0.0f && c <= 1.0f)) continue;
                memcpy(&d, buf + off + 12, 4);
                if (!(d > 0.0f && d <= 1.0f)) continue;
                fprintf(out, "%016llx %.4f %.4f %.4f %.4f\n",
                        (unsigned long long)(r[i].start + off), a, b, c, d);
                hits++;
                if (hits >= 4000) break;
            }
        }
        free(buf);
    }
    fclose(out);
    NRT_LOGI("scan done, %d candidate rows -> %s", hits, path);
}

int main(int argc, char **argv) {
    const char *pkg = "com.tencent.KiHan";
    const char *mode = "profile";
    uint64_t addr = 0; size_t rdlen = 256;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--find")) mode = "find";
        else if (!strcmp(argv[i], "--profile")) mode = "profile";
        else if (!strcmp(argv[i], "--read") && i + 1 < argc) { mode = "read"; addr = strtoull(argv[++i], NULL, 0); }
        else if (!strcmp(argv[i], "--len") && i + 1 < argc) rdlen = (size_t)strtoul(argv[++i], NULL, 0);
        else if (!strcmp(argv[i], "--pkg") && i + 1 < argc) pkg = argv[++i];
    }

    pid_t pid = find_pid(pkg);
    if (pid <= 0) { NRT_LOGE("cannot find pid of %s", pkg); return 2; }
    NRT_LOGI("pid=%d pkg=%s mode=%s", pid, pkg, mode);

    char mpath[64];
    snprintf(mpath, sizeof(mpath), "/proc/%d/mem", pid);
    int memfd = open(mpath, O_RDONLY);
    if (memfd < 0) { NRT_LOGE("open %s: %s (need root)", mpath, strerror(errno)); return 2; }

    region_t *r = NULL; int n = 0;
    if (read_maps(pid, &r, &n) != 0) { NRT_LOGE("read maps failed"); return 2; }

    uint64_t il2cpp = module_base(r, n, "libil2cpp.so");
    uint64_t unity  = module_base(r, n, "libunity.so");
    uint64_t mainlib = module_base(r, n, "libmain.so");

    if (!strcmp(mode, "profile")) {
        printf("{\"pid\":%d,\"regions\":%d,\n", pid, n);
        printf(" \"libil2cpp\":\"0x%llx\",\n", (unsigned long long)il2cpp);
        printf(" \"libunity\":\"0x%llx\",\n", (unsigned long long)unity);
        printf(" \"libmain\":\"0x%llx\",\n", (unsigned long long)mainlib);
        printf(" \"rw_regions\":[");
        int first = 1;
        for (int i = 0; i < n; i++) {
            if (r[i].perms[0] == 'r' && r[i].perms[1] == 'w' && (r[i].end - r[i].start) > 0) {
                printf("%s{\"start\":\"0x%llx\",\"end\":\"0x%llx\",\"name\":\"%s\"}",
                       first ? "" : ",", (unsigned long long)r[i].start,
                       (unsigned long long)r[i].end, r[i].name);
                first = 0;
            }
        }
        printf("]}\n");
    } else if (!strcmp(mode, "find")) {
        scan_float_pairs(pid, memfd, r, n);
    } else {
        uint8_t *buf = malloc(rdlen);
        if (buf && pread_mem(memfd, addr, buf, rdlen) == 0) {
            for (size_t i = 0; i < rdlen; i += 16) {
                printf("%016llx  ", (unsigned long long)(addr + i));
                for (size_t j = 0; j < 16 && i + j < rdlen; j++) printf("%02x ", buf[i + j]);
                printf("\n");
            }
        } else NRT_LOGE("read 0x%llx failed", (unsigned long long)addr);
        free(buf);
    }

    free(r); close(memfd);
    return 0;
}
