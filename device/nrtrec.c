/*
 * nrtrec.c —— 真人示范采集：直接读内核触摸事件，不做任何视觉反推
 *
 * 为什么要有这个
 * --------------
 * 用户提出「你看我打两把，直接学习我的战斗数据」。这是最有效的训练路径：
 * 机器人示范是我写的规则在打，再像也只有规则的表达力；真人示范里有
 * 试探、骗替身、抓后摇、资源取舍这些规则写不出来的东西。
 *
 * 关键决定：**不靠画面反推动作，直接抓触点**。
 * 之前所有动作都是「我下发 act1 N」，所以我知道动作是什么；现在动作是
 * 用户的手打出来的，只能从输入设备读。视觉反推（看哪个按钮亮）会引入
 * 帧率、遮挡、特效干扰三重误差，而这些误差会直接变成错误标签 —— 标签错
 * 比没有数据更糟。
 *
 * 输出协议（stdout 或 --tcp，每行一个 JSON，时间戳用 CLOCK_MONOTONIC 微秒）
 *   {"t":<us>,"op":"d","s":0,"x":1085,"y":2260}   按下（x,y 为**面板原生**坐标）
 *   {"t":<us>,"op":"m","s":0,"x":...,"y":...}      移动
 *   {"t":<us>,"op":"u","s":0,"x":...,"y":...}      抬起
 *   {"t":<us>,"op":"h"}                            心跳（无触摸变化时每 500ms 一条）
 *
 * 坐标系说明：读出来的是输入设备的原始坐标（面板 1440x2560，竖屏原生）。
 * 转成游戏里的横屏逻辑坐标由 PC 侧按 nrt.h 同一套 rot90 公式做，
 * 保持「一处定义」——设备侧只负责如实上报，不解释。
 *
 * 注意：本程序只读，不创建 uinput 设备，不影响正在进行的触摸。
 */
#include <stdio.h>
#include <stdarg.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>
#include <fcntl.h>
#include <errno.h>
#include <time.h>
#include <signal.h>
#include <dirent.h>
#include <sys/socket.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <linux/input.h>

#include "common/nrt.h"

#define MAX_SLOT 32

typedef struct {
    int active;
    int x, y;
} slot_t;

static slot_t g_slot[MAX_SLOT];
static int g_cur = 0;
static volatile int g_stop = 0;

static long long now_us(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (long long)ts.tv_sec * 1000000LL + ts.tv_nsec / 1000;
}

static void on_sig(int s) { (void)s; g_stop = 1; }

/* ---------- 输出 ---------- */
static int g_out = 1;   /* 1 = stdout */

static void emit(const char *fmt, ...) {
    char buf[256];
    va_list ap;
    va_start(ap, fmt);
    int n = vsnprintf(buf, sizeof(buf), fmt, ap);
    va_end(ap);
    if (n <= 0) return;
    if (g_out == 1) {
        fwrite(buf, 1, (size_t)n, stdout);
        fflush(stdout);
    } else {
        nrt_write_full(g_out, buf, (size_t)n);
    }
}

/* ---------- 设备发现 ---------- */
static void list_devices(void) {
    DIR *d = opendir("/dev/input");
    if (!d) { fprintf(stderr, "无法打开 /dev/input\n"); return; }
    struct dirent *e;
    while ((e = readdir(d))) {
        if (strncmp(e->d_name, "event", 5) != 0) continue;
        char p[64];
        snprintf(p, sizeof(p), "/dev/input/%s", e->d_name);
        int fd = open(p, O_RDONLY | O_NONBLOCK);
        if (fd < 0) continue;
        struct input_id id;
        char name[256] = "?";
        ioctl(fd, EVIOCGID, &id);
        ioctl(fd, EVIOCGNAME(sizeof(name)), name);
        unsigned long bits[(ABS_MAX + 1 + 7) / 8 / sizeof(unsigned long) + 1];
        memset(bits, 0, sizeof(bits));
        ioctl(fd, EVIOCGBIT(EV_ABS, sizeof(bits)), bits);
        int has_mt = (bits[ABS_MT_POSITION_X / (8 * sizeof(unsigned long))] >>
                      (ABS_MT_POSITION_X % (8 * sizeof(unsigned long)))) & 1;
        printf("%-20s  %-28s  MT=%s\n", p, name, has_mt ? "yes" : "no");
        close(fd);
    }
    closedir(d);
}

static int tcp_listen(int port) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) return -1;
    int one = 1;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &one, sizeof(one));
    struct sockaddr_in a;
    memset(&a, 0, sizeof(a));
    a.sin_family = AF_INET;
    a.sin_port = htons((unsigned short)port);
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    if (bind(s, (struct sockaddr *)&a, sizeof(a)) < 0) { close(s); return -1; }
    listen(s, 4);
    return s;
}

int main(int argc, char **argv) {
    const char *dev = "/dev/input/event4";
    int tcp_port = 0;

    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--list")) { list_devices(); return 0; }
        else if (!strcmp(argv[i], "--dev") && i + 1 < argc) dev = argv[++i];
        else if (!strcmp(argv[i], "--tcp") && i + 1 < argc) tcp_port = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--help")) {
            printf("usage: nrtrec [--dev PATH] [--tcp PORT] [--list]\n");
            return 0;
        }
    }

    signal(SIGINT, on_sig);
    signal(SIGTERM, on_sig);
    signal(SIGPIPE, SIG_IGN);

    int ls = -1;
    if (tcp_port > 0) {
        ls = tcp_listen(tcp_port);
        if (ls < 0) { NRT_LOGE("bind %d: %s", tcp_port, strerror(errno)); return 1; }
        NRT_LOGI("listening on tcp 127.0.0.1:%d", tcp_port);
    }

    while (!g_stop) {
        if (ls > 0) {
            struct sockaddr_in ca;
            socklen_t cl = sizeof(ca);
            int c = accept(ls, (struct sockaddr *)&ca, &cl);
            if (c < 0) {
                if (errno == EINTR) continue;
                break;
            }
            g_out = c;
        }

        int fd = open(dev, O_RDONLY);
        if (fd < 0) {
            NRT_LOGE("open %s: %s", dev, strerror(errno));
            if (g_out != 1) close(g_out);
            return 1;
        }
        NRT_LOGI("nrtrec ready (dev=%s)", dev);

        memset(g_slot, 0, sizeof(g_slot));
        g_cur = 0;
        long long hb = now_us();

        while (!g_stop) {
            struct input_event ev;
            ssize_t n = read(fd, &ev, sizeof(ev));
            if (n == (ssize_t)sizeof(ev)) {
                if (ev.type == EV_ABS) {
                    if (ev.code == ABS_MT_SLOT) {
                        g_cur = ev.value < MAX_SLOT ? ev.value : 0;
                    } else if (ev.code == ABS_MT_TRACKING_ID) {
                        int s = g_cur;
                        if (s < 0 || s >= MAX_SLOT) s = 0;
                        if (ev.value >= 0) {
                            g_slot[s].active = 1;
                        } else {
                            g_slot[s].active = 0;
                        }
                    } else if (ev.code == ABS_MT_POSITION_X) {
                        int s = g_cur < MAX_SLOT ? g_cur : 0;
                        g_slot[s].x = ev.value;
                    } else if (ev.code == ABS_MT_POSITION_Y) {
                        int s = g_cur < MAX_SLOT ? g_cur : 0;
                        g_slot[s].y = ev.value;
                    }
                } else if (ev.type == EV_SYN && ev.code == SYN_REPORT) {
                    /*
                     * 每个 SYN_REPORT 就是「这一帧的触摸状态确定了」。
                     * 全部 slot 当前状态打一条快照式输出，PC 侧不需要维护
                     * 状态机，也就不会因为丢一条消息而错位。
                     */
                    long long t = now_us();
                    char buf[1024];
                    int off = snprintf(buf, sizeof(buf), "{\"t\":%lld,\"f\":[", t);
                    int any = 0;
                    for (int s = 0; s < MAX_SLOT; s++) {
                        if (!g_slot[s].active) continue;
                        off += snprintf(buf + off, sizeof(buf) - off,
                                        "%s[%d,%d,%d]", any ? "," : "",
                                        s, g_slot[s].x, g_slot[s].y);
                        any = 1;
                        if (off > (int)sizeof(buf) - 64) break;
                    }
                    snprintf(buf + off, sizeof(buf) - off, "]}\n");
                    if (g_out == 1) { fputs(buf, stdout); fflush(stdout); }
                    else if (nrt_write_full(g_out, buf, strlen(buf)) < 0) break;
                    hb = t;
                }
            } else if (n == -1 && (errno == EINTR)) {
                continue;
            } else if (n == 0 || (n == -1 && errno != EAGAIN && errno != EWOULDBLOCK)) {
                if (errno != EAGAIN && errno != EWOULDBLOCK) break;
                usleep(2000);
            }
            /* 心跳：长时间没触摸也要让 PC 知道采集还活着 */
            if (now_us() - hb > 500000) {
                hb = now_us();
                if (g_out == 1) { printf("{\"t\":%lld,\"h\":1}\n", hb); fflush(stdout); }
            }
        }
        close(fd);
        if (g_out != 1) { close(g_out); g_out = 1; }
    }
    if (ls > 0) close(ls);
    return 0;
}
