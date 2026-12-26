/*
 * nrtdirty —— soft-dirty 页追踪（把 2.5 GB 全量扫描压到几十 MB）
 *
 * 为什么需要它
 * ============
 * 之前所有「快照 A → 触发事件 → 快照 B」的失败，本质是采样太慢：
 * 一次全量 rw 扫描 84 秒，期间游戏每帧都在改内存（计时器、渲染、动画），
 * 84 秒后早就不在同一个状态了。soft-dirty 位能直接告诉我们
 * 「事件期间到底哪几十 MB 被动过」，让搜索量降两个数量级。
 *
 * pagemap 的坑
 * ============
 * /proc/<pid>/pagemap 覆盖**整个虚拟地址空间**，大小由最大 vma 决定。
 * 这个游戏 vma 到 0x7da6....（约 138 TB）→ 整份 pagemap 约 270 GB，
 * 绝不能整读。必须按 rw 段 pread。
 *
 * 用法
 * ====
 *   nrtdirty --pid 1234 --clear            清零 soft-dirty
 *   nrtdirty --pid 1234 --list             列出脏页（按段聚合）
 *   nrtdirty --pid 1234 --list --min 8     只列 >= 8 页的段
 *   nrtdirty --pid 1234 --list --dump F    把脏页地址写到文件 F（8 字节/条）
 *   nrtdirty --pid 1234 --probe            打印 rw 段统计
 */
#define _GNU_SOURCE
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <stdint.h>
#include <sys/types.h>
#include <sys/stat.h>

#define PAGE_SZ 4096
#define MAX_SEGS 32768
#define CHUNK_PAGES 131072u              /* 128K 页 = 512 KB 虚拟 = 1 MB pagemap */

#define SOFT_DIRTY (1ULL << 55)

struct seg { uint64_t lo, hi; char name[64]; int rw; };

static struct seg g_seg[MAX_SEGS];
static int g_nseg = 0;

static int read_maps(pid_t pid)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/maps", (int)pid);
    FILE *f = fopen(path, "r");
    if (!f) { perror("maps"); return -1; }
    char line[512];
    g_nseg = 0;
    while (fgets(line, sizeof(line), f) && g_nseg < MAX_SEGS) {
        uint64_t lo = 0, hi = 0;
        char perms[8] = {0};
        if (sscanf(line, "%lx-%lx %7s", &lo, &hi, perms) != 3) continue;
        struct seg *s = &g_seg[g_nseg++];
        s->lo = lo; s->hi = hi;
        s->rw = (perms[0] == 'r' && perms[1] == 'w');
        /* 名字：第 6 个字段起 */
        char *p = line;
        int sp = 0;
        while (*p && sp < 5) { if (*p == ' ') { sp++; while (*p == ' ') p++; continue; } p++; }
        s->name[0] = 0;
        if (*p) {
            size_t n = strlen(p);
            while (n && (p[n-1] == '\n')) p[--n] = 0;
            snprintf(s->name, sizeof(s->name), "%s", p);
        }
    }
    fclose(f);
    return 0;
}

static int do_clear(pid_t pid)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/clear_refs", (int)pid);
    int fd = open(path, O_WRONLY);
    if (fd < 0) { perror("clear_refs"); return -1; }
    ssize_t w = write(fd, "4", 1);
    close(fd);
    if (w != 1) { perror("clear_refs write"); return -1; }
    return 0;
}

static int do_list(pid_t pid, int min_pages, const char *dump)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/pagemap", (int)pid);
    int fd = open(path, O_RDONLY);
    if (fd < 0) { perror("pagemap"); return -1; }

    FILE *out = NULL;
    if (dump && *dump) {
        out = fopen(dump, "wb");
        if (!out) { perror("dump"); close(fd); return -1; }
    }

    uint64_t *buf = malloc((size_t)CHUNK_PAGES * 8);
    if (!buf) { fprintf(stderr, "oom\n"); close(fd); return -1; }

    uint64_t total_pages = 0, total_bytes = 0;
    int printed = 0;

    for (int i = 0; i < g_nseg; i++) {
        struct seg *s = &g_seg[i];
        if (!s->rw) continue;
        uint64_t n = (s->hi - s->lo) / PAGE_SZ;
        if (!n) continue;
        uint64_t dirty = 0;
        for (uint64_t p0 = 0; p0 < n; p0 += CHUNK_PAGES) {
            uint64_t cnt = n - p0;
            if (cnt > CHUNK_PAGES) cnt = CHUNK_PAGES;
            off_t off = (off_t)((s->lo / PAGE_SZ + p0) * 8);
            ssize_t got = pread(fd, buf, (size_t)cnt * 8, off);
            if (got <= 0) break;
            uint64_t m = (uint64_t)got / 8;
            for (uint64_t k = 0; k < m; k++) {
                if (buf[k] & SOFT_DIRTY) {
                    uint64_t addr = s->lo + (p0 + k) * PAGE_SZ;
                    dirty++;
                    if (out) fwrite(&addr, sizeof(addr), 1, out);
                }
            }
        }
        total_pages += dirty;
        total_bytes += dirty * PAGE_SZ;
        if ((int)dirty >= min_pages && dirty) {
            printed++;
            if (printed <= 40)
                printf("  0x%llx  %8llu 页 (%.2f MB)  %s\n",
                       (unsigned long long)s->lo,
                       (unsigned long long)dirty,
                       (double)dirty * PAGE_SZ / 1048576.0,
                       s->name[0] ? s->name : "[anon]");
        }
    }
    printf("[total] 脏页 %llu （%.2f MB）  涉及 %d 段\n",
           (unsigned long long)total_pages,
           (double)total_bytes / 1048576.0, printed);
    if (printed > 40) printf("  ...（只显示前 40 段）\n");
    free(buf);
    if (out) fclose(out);
    close(fd);
    return 0;
}

static void do_probe(pid_t pid)
{
    uint64_t bytes = 0; int n = 0;
    uint64_t maxaddr = 0;
    for (int i = 0; i < g_nseg; i++) {
        if (g_seg[i].hi > maxaddr) maxaddr = g_seg[i].hi;
        if (!g_seg[i].rw) continue;
        bytes += g_seg[i].hi - g_seg[i].lo;
        n++;
    }
    printf("[maps] 全部 %d 段, rw %d 段 / %.1f MB, 最大虚拟地址 0x%llx\n",
           g_nseg, n, (double)bytes / 1048576.0, (unsigned long long)maxaddr);
    printf("[pagemap] 整份大小 %.1f GB（绝不能整读，必须按段 pread）\n",
           (double)maxaddr / PAGE_SZ * 8.0 / 1073741824.0);
}

/* --entry ADDR：打印某个虚拟地址对应的 pagemap 项，验证 pread 与各标志位 */
static int do_entry(pid_t pid, uint64_t addr)
{
    char path[64];
    snprintf(path, sizeof(path), "/proc/%d/pagemap", (int)pid);
    int fd = open(path, O_RDONLY);
    if (fd < 0) { perror("pagemap"); return -1; }
    uint64_t e = 0;
    off_t off = (off_t)((addr / PAGE_SZ) * 8);
    ssize_t got = pread(fd, &e, 8, off);
    close(fd);
    if (got != 8) {
        printf("[entry] 0x%llx pread 失败 got=%d errno=%d\n",
               (unsigned long long)addr, (int)got, errno);
        return -1;
    }
    printf("[entry] 0x%llx off=%lld raw=0x%016llx present=%d swapped=%d "
           "file=%d soft_dirty=%d exclusive=%d pfn=%llu\n",
           (unsigned long long)addr, (long long)off,
           (unsigned long long)e,
           (int)(e >> 63), (int)((e >> 62) & 1), (int)((e >> 61) & 1),
           (int)((e >> 55) & 1), (int)((e >> 56) & 1),
           (unsigned long long)(e & ((1ULL << 55) - 1)));
    return 0;
}

int main(int argc, char **argv)
{
    pid_t pid = 0;
    int do_clear_flag = 0, do_list_flag = 0, do_probe_flag = 0;
    int min_pages = 1;
    uint64_t entry_addr = 0;
    int do_entry_flag = 0;
    const char *dump = NULL;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--pid") && i + 1 < argc) pid = (pid_t)atoi(argv[++i]);
        else if (!strcmp(argv[i], "--clear")) do_clear_flag = 1;
        else if (!strcmp(argv[i], "--list")) do_list_flag = 1;
        else if (!strcmp(argv[i], "--probe")) do_probe_flag = 1;
        else if (!strcmp(argv[i], "--entry") && i + 1 < argc) {
            entry_addr = strtoull(argv[++i], NULL, 0);
            do_entry_flag = 1;
        }
        else if (!strcmp(argv[i], "--min") && i + 1 < argc) min_pages = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--dump") && i + 1 < argc) dump = argv[++i];
    }
    if (!pid) { fprintf(stderr, "用法: nrtdirty --pid N --clear|--list|--probe|--entry ADDR\n"); return 2; }
    if (read_maps(pid) < 0) return 1;
    if (do_probe_flag) do_probe(pid);
    if (do_entry_flag) do_entry(pid, entry_addr);
    if (do_clear_flag) { if (do_clear(pid) < 0) return 1; printf("[clear] soft-dirty 已清零\n"); }
    if (do_list_flag) { if (do_list(pid, min_pages, dump) < 0) return 1; }
    if (!do_probe_flag && !do_clear_flag && !do_list_flag && !do_entry_flag) do_probe(pid);
    return 0;
}
