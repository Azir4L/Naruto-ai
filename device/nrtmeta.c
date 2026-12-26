#define _GNU_SOURCE
/*
 * nrtmeta.c —— 在游戏进程内存里找解密后的 il2cpp global-metadata
 *
 * 背景：
 *   APK 里的 assets/bin/Data/Managed/Metadata/global-metadata.dat 是加密的
 *   （首 4 字节 0x12724394，不是标准 0xFAB11BAF），Il2CppDumper 直接跑报
 *   "Metadata file not found or encrypted."
 *
 *   但 il2cpp 运行时必然要读取明文 metadata 才能初始化类系统。多数加固方案
 *   只做「加载后解密一次到内存」，或干脆是「hook read/fopen 返回明文」。
 *   所以运行时内存里极可能存在完整的明文 metadata 副本。
 *
 * 判据（标准 Unity il2cpp 1.x global-metadata header）：
 *   offset 0  : u32 sanity == 0xFAB11BAF
 *   offset 4  : u32 version （常见 24 / 27 / 29 / 31）
 *   offset 8  : u32 stringLiteralOffset
 *   offset 12 : u32 stringLiteralSize
 *   ...
 *   offset 0x108 附近: u32 stringOffset / stringSize
 *
 * 本工具只做「扫描 + 报告」，不写任何东西。
 *
 * 用法：
 *   nrtmeta --pid 2014                 扫全部 rw 段找 0xFAB11BAF
 *   nrtmeta --pid 2014 --dump out.bin  找到后把前 N MB 落盘（默认 64MB）
 *   nrtmeta --pid 2014 --all           连 r-x 段也扫
 *   nrtmeta --pid 2014 --probe         只打印段表
 *
 * 输出 JSON：
 *   {"hits":[{"addr":"0x...","seg":"[anon]/libil2cpp.so","version":29,
 *             "hdr":{...前 0x48 字节的关键字段...}}], "segments":N, "bytes":N}
 */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <errno.h>
#include <fcntl.h>
#include <unistd.h>
#include <stdint.h>
#include <sys/uio.h>
#include <sys/stat.h>

#include "common/nrt.h"

#define MAX_SEGS 40000
#define MAGIC 0xFAB11BAF

typedef struct {
    uint64_t lo, hi;
    char perm[8];
    char name[256];
} seg_t;

static seg_t g_segs[MAX_SEGS];
static int g_nseg = 0;
static int g_pid = 0;   /* process_vm_readv 的第一个参数必须是目标 pid，不能是 0 */

static int load_maps(int pid, int all_perms) {
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/maps", pid);
    FILE *f = fopen(path, "r");
    if (!f) { NRT_LOGE("open %s: %s", path, strerror(errno)); return -1; }

    char line[1024];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAX_SEGS) {
        uint64_t lo, hi;
        char perm[8] = {0}, name[256] = {0};
        int n = sscanf(line, "%lx-%lx %7s %*s %*s %*s %255s", &lo, &hi, perm, name);
        if (n < 3) continue;
        if (perm[0] != 'r') continue;              /* 至少要可读 */
        if (!all_perms && perm[1] != 'w') continue; /* 默认只看 rw */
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
    struct iovec local = { buf, len };
    struct iovec remote = { (void *)(uintptr_t)addr, len };
    return process_vm_readv(g_pid, &local, 1, &remote, 1, 0);
}

/* 校验候选地址是否像一份完整的 il2cpp metadata 头 */
static int looks_like_metadata(int fd, uint64_t addr, uint32_t *out_ver,
                               uint32_t *out_str_off, uint32_t *out_str_sz) {
    uint8_t hdr[0x140];
    ssize_t r = vm_read(fd, addr, hdr, sizeof(hdr));
    if (r < 0x140) return 0;

    uint32_t magic = *(uint32_t *)(hdr + 0);
    if (magic != MAGIC) return 0;

    uint32_t ver = *(uint32_t *)(hdr + 4);
    if (ver < 16 || ver > 40) return 0;

    /* stringLiteral / string 段大小应当合理（>0 且 < 512MB） */
    uint32_t sl_off = *(uint32_t *)(hdr + 8);
    uint32_t sl_sz = *(uint32_t *)(hdr + 12);
    if (sl_sz == 0 || sl_sz > (512u << 20)) return 0;

    /* offset 段起点应 >= 头长度 */
    if (sl_off < 0x100) return 0;

    *out_ver = ver;
    *out_str_off = sl_off;
    *out_str_sz = sl_sz;
    return 1;
}

static void hexdump_fields(FILE *out, const uint8_t *hdr, int n) {
    fprintf(out, "\"words\":[");
    for (int i = 0; i < n; i++) {
        uint32_t v = *(const uint32_t *)(hdr + i * 4);
        fprintf(out, "%s%u", i ? "," : "", v);
    }
    fprintf(out, "]");
}

int main(int argc, char **argv) {
    int pid = 0, all_perms = 0, probe = 0;
    const char *needle = NULL;
    uint64_t dump_bytes = 64ull << 20;
    const char *dump_path = NULL;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) pid = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--all")) all_perms = 1;
        else if (!strcmp(argv[i], "--probe")) probe = 1;
        else if (!strcmp(argv[i], "--str") && i + 1 < argc) needle = argv[++i];
        else if (!strcmp(argv[i], "--dump") && i + 1 < argc) dump_path = argv[++i];
        else if (!strcmp(argv[i], "--dump-mb") && i + 1 < argc)
            dump_bytes = (uint64_t)atoll(argv[++i]) << 20;
        else {
            fprintf(stderr,
                "usage: nrtmeta --pid N [--all] [--probe] "
                "[--dump PATH] [--dump-mb N]\n");
            return 1;
        }
    }
    g_pid = pid;
    if (!pid) {
        fprintf(stderr, "usage: nrtmeta --pid N [--all] [--probe] [--dump PATH]\n");
        return 1;
    }

    if (load_maps(pid, all_perms) < 0) return 2;

    uint64_t total = 0;
    for (int i = 0; i < g_nseg; i++) total += g_segs[i].hi - g_segs[i].lo;
    NRT_LOGI("segments=%d bytes=%.1f MB all_perms=%d", g_nseg,
             total / 1048576.0, all_perms);

    if (probe) {
        for (int i = 0; i < g_nseg && i < 60; i++)
            printf("  %012lx-%012lx %s %6.1f MB %s\n", g_segs[i].lo, g_segs[i].hi,
                   g_segs[i].perm, (g_segs[i].hi - g_segs[i].lo) / 1048576.0,
                   g_segs[i].name);
        return 0;
    }

    char proc_mem[64];
    snprintf(proc_mem, sizeof(proc_mem), "/proc/%d/mem", pid);
    int fd = open(proc_mem, O_RDONLY);
    if (fd < 0) { NRT_LOGE("open %s: %s", proc_mem, strerror(errno)); return 2; }

    /* 按 4 字节对齐扫描，先只读每段开头 4 字节做快速过滤 */
    const size_t CHUNK = 4u << 20;
    uint8_t *buf = (uint8_t *)malloc(CHUNK);
    if (!buf) { close(fd); return 3; }

    int hits = 0;

    /* --str 模式：按子串扫描（用于验证某段内存里是否真有明文类名字符串） */
    if (needle) {
        size_t nl = strlen(needle);
        int found = 0;
        printf("{\"needle\":\"%s\",\"hits\":[", needle);
        for (int s = 0; s < g_nseg; s++) {
            uint64_t lo = g_segs[s].lo, hi = g_segs[s].hi;
            for (uint64_t base = lo; base < hi; ) {
                size_t want = (size_t)((hi - base) < CHUNK ? (hi - base) : CHUNK);
                ssize_t got = vm_read(fd, base, buf, want);
                if (got <= 0) { base += want; continue; }
                for (ssize_t off = 0; off + (ssize_t)nl <= got; off++) {
                    if (buf[off] != (uint8_t)needle[0]) continue;
                    if (memcmp(buf + off, needle, nl)) continue;
                    if (found) printf(",");
                    printf("{\"addr\":\"0x%lx\",\"seg\":\"%s\",\"perm\":\"%s\"}",
                           base + (uint64_t)off, g_segs[s].name, g_segs[s].perm);
                    found++;
                    if (found >= 50) goto strdone;
                }
                base += (uint64_t)want;
            }
        }
strdone:
        printf("],\"hits_total\":%d,\"segments\":%d}", found, g_nseg);
        printf("%c", 10);
        free(buf);
        close(fd);
        return found ? 0 : 4;
    }

    printf("{\"hits\":[");
    for (int s = 0; s < g_nseg; s++) {
        uint64_t lo = g_segs[s].lo, hi = g_segs[s].hi;
        for (uint64_t base = lo; base < hi; ) {
            size_t want = (size_t)((hi - base) < CHUNK ? (hi - base) : CHUNK);
            ssize_t got = vm_read(fd, base, buf, want);
            if (got <= 0) { base += want; continue; }

            for (ssize_t off = 0; off + 0x140 <= got; off += 4) {
                if (*(uint32_t *)(buf + off) != MAGIC) continue;
                uint64_t addr = base + (uint64_t)off;
                uint32_t ver = 0, so = 0, ss = 0;
                if (!looks_like_metadata(fd, addr, &ver, &so, &ss)) continue;

                if (hits) printf(",");
                printf("{\"addr\":\"0x%lx\",\"seg\":\"%s\",\"perm\":\"%s\","
                       "\"version\":%u,\"str_off\":%u,\"str_size\":%u,\"hdr\":",
                       addr, g_segs[s].name, g_segs[s].perm, ver, so, ss);
                {
                    uint8_t hdr[0x140];
                    if (vm_read(fd, addr, hdr, sizeof(hdr)) == (ssize_t)sizeof(hdr))
                        hexdump_fields(stdout, hdr, 16);
                    else
                        fprintf(stdout, "null");
                }
                printf("}");
                hits++;

                if (dump_path && hits == 1) {
                    FILE *o = fopen(dump_path, "wb");
                    if (o) {
                        uint64_t left = (hi - addr < dump_bytes) ? (hi - addr) : dump_bytes;
                        uint64_t cur = addr;
                        uint8_t *big = (uint8_t *)malloc(1u << 20);
                        if (big) {
                            while (left > 0) {
                                size_t want2 = (size_t)(left < (1u << 20) ? left : (1u << 20));
                                ssize_t g2 = vm_read(fd, cur, big, want2);
                                if (g2 <= 0) break;
                                fwrite(big, 1, (size_t)g2, o);
                                cur += (uint64_t)g2;
                                left -= (uint64_t)g2;
                            }
                            free(big);
                        }
                        fclose(o);
                        NRT_LOGI("dumped first hit to %s", dump_path);
                    }
                }
            }
            base += (uint64_t)want;
        }
    }
    printf("],\"hits_total\":%d,\"segments\":%d}", hits, g_nseg);
    printf("\n");

    free(buf);
    close(fd);
    return hits ? 0 : 4;
}
