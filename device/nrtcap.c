/*
 * nrtcap — 屏幕采集守护（帧流 -> stdout 或 bin 文件）
 *
 * 走最稳的路径：fork/exec /system/bin/screencap 写 raw，再在父进程做
 * 160x90 最近邻下采样。设备内实测 0.13s/帧（约 7.7fps 上限），
 * 想更高只能上 SurfaceControl JNI（见 docs/07-capture-backends.md）。
 *
 * 用法：
 *   nrtcap --fps 20 --out /data/local/tmp/nrt/cap.bin --seconds 30
 *   nrtcap --pipe              # 帧流走 stdout（供 nrtai 直接消费）
 *
 * 帧格式（两个模式一致）：
 *   [u32 magic 0x4E525431]["NRT1"][u32 w][u32 h][u32 c]
 *   之后重复：[u64 ts_us][payload w*h*c RGB888]
 */
#define _GNU_SOURCE
#include <netinet/in.h>
#include <arpa/inet.h>
#include <poll.h>
#include "common/nrt.h"
#include <errno.h>
#include <fcntl.h>
#include <signal.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#define FRAME_MAGIC 0x4E525431u   /* "NRT1" */
#define RAW_PATH "/data/local/tmp/nrt/.cap.raw"

static volatile sig_atomic_t g_stop = 0;
static void on_sig(int s) { (void)s; g_stop = 1; }

/* 一次 screencap：写到 RAW_PATH，返回 0 成功 */
static int grab_raw(void) {
    pid_t pid = fork();
    if (pid == 0) {
        int fd = open(RAW_PATH, O_WRONLY | O_CREAT | O_TRUNC, 0600);
        if (fd < 0) _exit(3);
        dup2(fd, STDOUT_FILENO);
        close(fd);
        execl("/system/bin/screencap", "screencap", (char *)NULL);
        _exit(4);
    }
    if (pid < 0) return -1;
    int st = 0;
    if (waitpid(pid, &st, 0) < 0) return -1;
    if (!WIFEXITED(st) || WEXITSTATUS(st) != 0) return -1;
    return 0;
}

/* screencap raw 头：w,h,format,[dataspace] 共 12 或 16 字节 */
static int read_raw_header(int fd, uint32_t *w, uint32_t *h, uint32_t *fmt, off_t *hoff) {
    uint32_t buf[4];
    ssize_t n = read(fd, buf, sizeof(buf));
    if (n < 12) return -1;
    *w = buf[0]; *h = buf[1]; *fmt = buf[2];
    *hoff = (n >= 16) ? 16 : 12;
    return 0;
}

/* 最近邻下采样 RGBA -> RGB，目标尺寸可配 */
static void downsample_to(const uint8_t *src, uint32_t sw, uint32_t sh,
                          uint8_t *dst, int dw, int dh) {
    for (int y = 0; y < dh; y++) {
        uint32_t sy = (uint32_t)y * sh / dh;
        const uint8_t *row = src + (size_t)sy * sw * 4;
        for (int x = 0; x < dw; x++) {
            uint32_t sx = (uint32_t)x * sw / dw;
            const uint8_t *p = row + (size_t)sx * 4;
            uint8_t *q = dst + ((size_t)y * dw + x) * 3;
            q[0] = p[0]; q[1] = p[1]; q[2] = p[2];
        }
    }
}

int main(int argc, char **argv) {
    int fps = 20, seconds = 0, pipe_mode = 0, tcp_port = 0;
    int out_w = NRT_FRAME_W, out_h = NRT_FRAME_H;
    const char *out_path = NULL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--fps") && i + 1 < argc) fps = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--seconds") && i + 1 < argc) seconds = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--out") && i + 1 < argc) out_path = argv[++i];
        else if (!strcmp(argv[i], "--pipe")) pipe_mode = 1;
        else if (!strcmp(argv[i], "--tcp") && i + 1 < argc) tcp_port = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--w") && i + 1 < argc) out_w = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--h") && i + 1 < argc) out_h = atoi(argv[++i]);
    }
    if (fps <= 0) fps = 20;

    signal(SIGINT, on_sig); signal(SIGTERM, on_sig);
    /* 客户端断开时 write 会收到 SIGPIPE，默认动作是杀进程 —— 必须忽略，
       否则 PC 侧一断开 nrtcap 就死，守护失效 */
    signal(SIGPIPE, SIG_IGN);

    int outfd = STDOUT_FILENO;
    if (out_path) {
        outfd = open(out_path, O_WRONLY | O_CREAT | O_TRUNC, 0644);
        if (outfd < 0) { NRT_LOGE("open %s: %s", out_path, strerror(errno)); return 2; }
    }

    /* --tcp：监听一个端口，连上后持续推帧，避免每帧一次 adb 进程 */
    int ls = -1;
    if (tcp_port > 0) {
        ls = socket(AF_INET, SOCK_STREAM, 0);
        if (ls < 0) { NRT_LOGE("socket: %s", strerror(errno)); return 2; }
        int on = 1;
        setsockopt(ls, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
        struct sockaddr_in a;
        memset(&a, 0, sizeof(a));
        a.sin_family = AF_INET;
        a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
        a.sin_port = htons((uint16_t)tcp_port);
        if (bind(ls, (struct sockaddr *)&a, sizeof(a)) < 0) {
            NRT_LOGE("bind %d: %s", tcp_port, strerror(errno)); return 2;
        }
        if (listen(ls, 4) < 0) { NRT_LOGE("listen: %s", strerror(errno)); return 2; }
        NRT_LOGI("nrtcap listening on tcp 127.0.0.1:%d", tcp_port);
        outfd = -1;
    }

    if (out_w <= 0 || out_w > 2560) out_w = NRT_FRAME_W;
    if (out_h <= 0 || out_h > 1440) out_h = NRT_FRAME_H;
    size_t out_pix = (size_t)out_w * out_h * 3;
    uint32_t magic = FRAME_MAGIC, fw = (uint32_t)out_w, fh = (uint32_t)out_h, fc = NRT_FRAME_C;

    uint8_t *frame = malloc(out_pix);
    if (!frame) return 2;

    int64_t t_end = seconds > 0 ? nrt_now_us() + (int64_t)seconds * 1000000 : 0;
    int64_t interval = 1000000 / fps;
    int frames = 0, fails = 0, sessions = 0;

    NRT_LOGI("nrtcap %s start fps=%d size=%dx%d out=%s mode=%s",
             NRT_VERSION, fps, out_w, out_h,
             out_path ? out_path : "stdout", pipe_mode ? "pipe" : "file");

    /* 外层循环：TCP 模式下客户端断开后回到 accept 继续等下一个，避免守护进程退出 */
    while (!g_stop) {
        if (tcp_port > 0) {
            outfd = accept(ls, NULL, NULL);
            if (outfd < 0) {
                if (errno == EINTR) continue;
                NRT_LOGE("accept: %s", strerror(errno));
                break;
            }
            sessions++;
            NRT_LOGI("client #%d connected", sessions);
            if (nrt_write_full(outfd, &magic, 4) != 0 ||
                nrt_write_full(outfd, &fw, 4) != 0 ||
                nrt_write_full(outfd, &fh, 4) != 0 ||
                nrt_write_full(outfd, &fc, 4) != 0) {
                NRT_LOGE("header send failed, drop client");
                close(outfd);
                outfd = -1;
                continue;
            }
        }

        int client_gone = 0;
        while (!g_stop && !client_gone) {
            int64_t t0 = nrt_now_us();
            if (t_end && t0 >= t_end) { g_stop = 1; break; }

            if (grab_raw() == 0) {
                int fd = open(RAW_PATH, O_RDONLY);
                if (fd >= 0) {
                    uint32_t w = 0, h = 0, fmt = 0; off_t hoff = 0;
                    if (read_raw_header(fd, &w, &h, &fmt, &hoff) == 0 && w && h) {
                        size_t need = (size_t)w * h * 4;
                        uint8_t *full = malloc(need);
                        if (full && nrt_read_full(fd, full, need) == (int)need) {
                            downsample_to(full, w, h, frame, out_w, out_h);
                            int64_t ts = nrt_now_us();
                            if (nrt_write_full(outfd, &ts, 8) == 0 &&
                                nrt_write_full(outfd, frame, out_pix) == 0)
                                frames++;
                            else
                                client_gone = 1;
                        } else fails++;
                        free(full);
                    } else fails++;
                    close(fd);
                } else fails++;
            } else fails++;

            if (client_gone) break;
            int64_t dt = nrt_now_us() - t0;
            int64_t sleep_us = interval - dt;
            if (sleep_us > 1000) usleep((useconds_t)sleep_us);
        }

        if (tcp_port > 0) {
            NRT_LOGI("client #%d disconnected (frames=%d)", sessions, frames);
            if (outfd >= 0) close(outfd);
            outfd = -1;
        }
    }

    free(frame);
    if (out_path) close(outfd);
    NRT_LOGI("nrtcap done frames=%d fails=%d sessions=%d", frames, fails, sessions);
    return 0;
}
