/*
 * nrtctl — 给 nrtact 发一行指令
 *
 * 支持两种通道：
 *   --tcp 9701                          （默认，配合 nrtact --tcp）
 *   --sock /data/local/tmp/nrt.sock     （配合 nrtact --sock）
 *
 *   nrtctl "move 2"
 *   nrtctl "act1 10"
 *   nrtctl --sock /data/local/tmp/nrt.sock "tap 0"
 *
 * 退出码：0 成功，2 连不上。
 */
#define _GNU_SOURCE
#include <arpa/inet.h>
#include <errno.h>
#include <netinet/in.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#define DEFAULT_SOCK "/data/local/tmp/nrt.sock"
#define DEFAULT_PORT 9701

static int tcp_connect(int port) {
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
    return fd;
}

static int unix_connect(const char *path) {
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    if (s < 0) return -1;
    struct sockaddr_un sa;
    memset(&sa, 0, sizeof(sa));
    sa.sun_family = AF_UNIX;
    snprintf(sa.sun_path, sizeof(sa.sun_path), "%s", path);
    if (connect(s, (struct sockaddr *)&sa, sizeof(sa)) < 0) {
        close(s);
        return -1;
    }
    return s;
}

static int write_all(int fd, const char *buf, size_t n) {
    size_t off = 0;
    while (off < n) {
        ssize_t w = write(fd, buf + off, n - off);
        if (w <= 0) return -1;
        off += (size_t)w;
    }
    return 0;
}

int main(int argc, char **argv) {
    const char *path = NULL;
    int port = DEFAULT_PORT;
    char msg[1024];
    size_t mlen = 0;
    msg[0] = 0;

    /*
     * 参数拼装：把所有非选项参数用空格连成一行命令。
     * 早先的实现是 `else msg = argv[i];`，只留最后一个参数 ——
     * `nrtctl act1 2` 会变成发 "2"，日志里出现 `unknown cmd: 2`，
     * 表现为「动作下发了但角色不动」。必须拼，不能覆盖。
     * 也支持 `nrtctl "act1 2"`（单参数本身已带空格）。
     */
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--sock") && i + 1 < argc) { path = argv[++i]; continue; }
        if (!strcmp(argv[i], "--tcp") && i + 1 < argc) { port = atoi(argv[++i]); continue; }
        size_t al = strlen(argv[i]);
        if (mlen + al + 2 >= sizeof(msg)) break;
        if (mlen) msg[mlen++] = ' ';
        memcpy(msg + mlen, argv[i], al);
        mlen += al;
        msg[mlen] = 0;
    }
    if (!mlen) {
        fprintf(stderr, "usage: nrtctl [--tcp PORT | --sock PATH] <command...>\n");
        return 1;
    }

    int s = path ? unix_connect(path) : tcp_connect(port);
    if (s < 0) {
        if (path)
            fprintf(stderr, "connect %s: %s\n", path, strerror(errno));
        else
            fprintf(stderr, "connect tcp 127.0.0.1:%d: %s\n", port, strerror(errno));
        return 2;
    }

    if (write_all(s, msg, mlen) < 0) { perror("write"); close(s); return 3; }
    if (write_all(s, "\n", 1) < 0) { perror("write"); close(s); return 3; }

    close(s);
    return 0;
}
