/*
 * nrtact — 动作注入守护（uinput 多点触控）
 *
 * 创建一个与物理屏 absinfo 一致的虚拟触摸屏，通过 stdin 接收文本指令。
 * 写进 uinput 的是 **portrait 原生坐标**，由 InputReader 按 display rotation 旋转，
 * 所以外部一律用 landscape 逻辑坐标（2560x1440），由 nrt_logical_to_native() 换算。
 *
 * 指令：
 *   move <dir>              摇杆方向 0..7 = N,NE,E,SE,S,SW,W,NW；8 = 松开
 *   hold <btn>              按下技能键 0..5（不放）
 *   release                 松开技能键
 *   tap <btn>               按 hold_ms（默认 55）后松开
 *   aim <x> <y>             第三指按到逻辑坐标（技能方向/取消）
 *   aimup                   抬起第三指
 *   act <f0..f14>           15 维分数向量，argmax 后执行（离散策略）
 *   combo <btn> <ms>        按住某键 ms 毫秒（用于蓄力/长按技能）
 *   setbtn <i> <x> <y>      覆盖第 i 个按钮的逻辑坐标（标定用）
 *   setstick <cx> <cy> <r>  覆盖摇杆参数（标定用）
 *   probe                   打印当前布局与手指状态
 *   reset                   全部抬起
 *   quit
 *
 * 两种输入通道：
 *   （默认）stdin 文本行      —— 适合 `nrtact < script.txt` 批量回放
 *   --sock /path/nrt.sock    —— unix 域套接字，每次连接发一行即可，
 *                               适合"外部进程零星下发指令"（stdin FIFO 那种
 *                               写法要求写端常驻，外部进程一退出就 EOF 断流）
 *
 * 手指分配：slot0 = 摇杆，slot1 = 技能键，slot2 = 瞄准/第三指
 */
#define _GNU_SOURCE
#include "common/nrt.h"

int nrt_map_mode = NRT_MAP_SCALE;   /* 雷电默认 scale；MuMu 用 --map rot90 */
#include <errno.h>
#include <fcntl.h>
#include <linux/input.h>
#include <linux/uinput.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <netinet/in.h>
#include <arpa/inet.h>
#include <unistd.h>

/* ---------- 按钮布局（landscape 逻辑坐标，按 2560x1440 截图实测）----------
 *
 * **2026-11-02 全量重标定**：旧值 {2340,1200}/{2115,1285}/{2013,1070}/{2285,900}
 * 是早期在 MuMu 上量的，在雷电 2560x1440 下 `tap 1..3` 掉血恒 0（全部点空）。
 * 换成下面这组坐标后实测：tap1 -0.1407 / tap2 -0.0517 / tap3 -0.1135，全部命中。
 *
 * 技能编号由用户确认：**从最底下那个图标开始，按顺时针依次是一技能、二技能、
 * 三技能（奥义）**。以普攻大圆 (2224,1168) 为圆心看方位角：
 *   最下方 ~6 点  (2064,1264)  → 一技能
 *   顺时针到 ~10 点 (2024, 992) → 二技能
 *   顺时针到 ~12 点 (2288, 904) → 三技能（奥义）
 */
int nrt_btn_pos[NRT_NUM_BTN][2] = {
    /* 2026-11-03 按闪电 kmp 归一化坐标重算（x/10000*2560, y/10000*1440）。
       来源：vms/customizeConfigs/com.tencent.KiHan_2560x1440(火影).kmp
       J 普攻(8940,8205) U 技能1(7821,8887) I 技能2(7949,6897) O 技能3(8997,6038)
       SPACE 替身(6775,8944) K 密卷(8997,4073) L 通灵(8997,2397)
       旧值偏 64~104 px（密卷、通灵偏最多），已全部对齐。 */
    {2289, 1182},  /* 0 普攻 J */
    {2002, 1280},  /* 1 一技能 U */
    {2035,  993},  /* 2 二技能 I */
    {2303,  869},  /* 3 三技能/奥义 O */
    {1734, 1288},  /* 4 替身 SPACE */
    {1900, 1180},  /* 5 备用（按钮环内侧安全区） */
    {2303,  345},  /* 6 通灵 L */
    {2303,  587},  /* 7 密卷 K */
};
/* 摇杆几何（权威）：kmp ClassKeyboardDisc origin=(1709,7672) radius=772，10000 归一化
 *   cx = 1709/10000*2560 = 437.5    cy = 7672/10000*1440 = 1104.8    r = 772/10000*2560 = 197.6
 * 截图实测回中帽心 (436.2,1100.7)，与上式差 (-1.3,-4.1)，吻合。
 * 旧值 (400,1120,150) 是错的：中心偏 (-37.5,+15.2) 让 8 向各被旋转 -15.6°~+12.8°；
 * 半径 150 只有真实盘半径的 77%，直向吃不满行程。 */
int nrt_stick_cx = 437, nrt_stick_cy = 1105, nrt_stick_r = 198;

static int g_fd = -1;
static int g_slot_active[3] = {0, 0, 0};   /* 0=move 1=btn 2=aim */
static int g_cur_btn = -1;
static int g_cur_dir = NRT_MOVE_STILL;
static int g_hold_ms = 55;

/* ---------- 底层 event 写入 ---------- */
static void emit(int type, int code, int val) {
    struct input_event ev;
    memset(&ev, 0, sizeof(ev));
    ev.type = type; ev.code = code; ev.value = val;
    if (nrt_write_full(g_fd, &ev, sizeof(ev)) < 0)
        NRT_LOGE("write event failed: %s", strerror(errno));
}
static void emit_syn(void) { emit(EV_SYN, SYN_REPORT, 0); }

/* ---------- uinput 初始化：absinfo 与物理屏 event4 对齐 ----------
 *
 * 两个关键点，缺一不可（实测踩过）：
 *
 * 1) **绝对轴范围必须写进 uinput_user_dev.absmin/absmax**。
 *    UI_ABS_SETUP 在部分内核/旧 uinput 头下静默失败，getevent -pl 看到
 *    `ABS_MT_POSITION_X : value 0, min 0, max 0` —— 于是所有触摸都落到 (0,0)，
 *    画面上看起来"有反应"其实只是游戏自己的待机动画。用 udev.absmin/absmax
 *    是 libevdev/uinput 全版本都吃的老写法。
 *
 * 2) **必须设 INPUT_PROP_DIRECT**。没这个属性，InputReader 会把设备当
 *    TOUCHPAD（触摸板）而不是 TOUCHSCREEN，坐标不进窗口、不进游戏，
 *    dumpsys input 里会显示 `Sources: MOUSE` 或 `Classes: TOUCHPAD`。
 *    物理屏 event4 的 Classes 就是 `TOUCH | TOUCH_MT`，我们要与之一致。
 */
static int uinput_setup(void) {
    int fd = open("/dev/uinput", O_WRONLY | O_NONBLOCK);
    if (fd < 0) { NRT_LOGE("open /dev/uinput: %s", strerror(errno)); return -1; }

    struct uinput_user_dev udev;
    memset(&udev, 0, sizeof(udev));
    snprintf(udev.name, UINPUT_MAX_NAME_SIZE, "nrt-virtual-touch");
    udev.id.bustype = BUS_VIRTUAL;
    udev.id.vendor  = 0x4e52;   /* "NR" */
    udev.id.product = 0x5441;   /* "TA" */
    udev.id.version = 1;

    /* --- 绝对轴范围（写进 udev，最保险）--- */
    udev.absmin[ABS_MT_SLOT]        = 0;  udev.absmax[ABS_MT_SLOT]        = 31;
    udev.absmin[ABS_MT_TRACKING_ID] = 0;  udev.absmax[ABS_MT_TRACKING_ID] = 65535;
    udev.absmin[ABS_MT_POSITION_X]  = 0;  udev.absmax[ABS_MT_POSITION_X]  = NRT_PANEL_W - 1;
    udev.absmin[ABS_MT_POSITION_Y]  = 0;  udev.absmax[ABS_MT_POSITION_Y]  = NRT_PANEL_H - 1;
    udev.absmin[ABS_MT_PRESSURE]    = 0;  udev.absmax[ABS_MT_PRESSURE]    = 255;

    /* --- 事件类型与位 --- */
    ioctl(fd, UI_SET_EVBIT, EV_SYN);
    ioctl(fd, UI_SET_EVBIT, EV_KEY);
    ioctl(fd, UI_SET_EVBIT, EV_ABS);

    ioctl(fd, UI_SET_KEYBIT, BTN_TOUCH);
    ioctl(fd, UI_SET_KEYBIT, BTN_TOOL_FINGER);
    ioctl(fd, UI_SET_KEYBIT, BTN_MOUSE);

    ioctl(fd, UI_SET_ABSBIT, ABS_MT_SLOT);
    ioctl(fd, UI_SET_ABSBIT, ABS_MT_TRACKING_ID);
    ioctl(fd, UI_SET_ABSBIT, ABS_MT_POSITION_X);
    ioctl(fd, UI_SET_ABSBIT, ABS_MT_POSITION_Y);
    ioctl(fd, UI_SET_ABSBIT, ABS_MT_PRESSURE);

    /* --- 关键属性：DIRECT = 直接映射到屏幕的触摸屏 ---
     * 只加 DIRECT，**不要**加 INPUT_PROP_POINTER。实测加 POINTER 后
     * EventHub 把设备归成 `TOUCH | TOUCH_MT | BATTERY | TOUCHPAD`，
     * InputReader 走 TouchpadInputMapper，坐标不进游戏窗口。
     * 物理屏 event4 的类目是 `TOUCH | TOUCH_MT | BATTERY`，我们要对齐它。
     */
#ifdef INPUT_PROP_DIRECT
    if (ioctl(fd, UI_SET_PROPBIT, INPUT_PROP_DIRECT) < 0)
        NRT_LOGE("UI_SET_PROPBIT(DIRECT) failed: %s", strerror(errno));
#endif

    if (nrt_write_full(fd, &udev, sizeof(udev)) < 0) {
        NRT_LOGE("write uinput_user_dev: %s", strerror(errno));
        close(fd); return -1;
    }
    if (ioctl(fd, UI_DEV_CREATE) < 0) {
        NRT_LOGE("UI_DEV_CREATE: %s", strerror(errno));
        close(fd); return -1;
    }

    /* 再补一次 UI_ABS_SETUP，内核支持就用，不支持已经被 udev 兜住 */
    struct uinput_abs_setup ax;
    memset(&ax, 0, sizeof(ax));
    ax.code = ABS_MT_POSITION_X; ax.absinfo.minimum = 0; ax.absinfo.maximum = NRT_PANEL_W - 1;
    ioctl(fd, UI_ABS_SETUP, &ax);
    memset(&ax, 0, sizeof(ax));
    ax.code = ABS_MT_POSITION_Y; ax.absinfo.minimum = 0; ax.absinfo.maximum = NRT_PANEL_H - 1;
    ioctl(fd, UI_ABS_SETUP, &ax);

    usleep(200 * 1000);   /* 等 InputReader 枚举新设备 */
    return fd;
}

/* ---------- 手指操作 ---------- */
static int g_tid_next = 100;

static void finger_down(int slot, int px, int py) {
    emit(EV_ABS, ABS_MT_SLOT, slot);
    emit(EV_ABS, ABS_MT_TRACKING_ID, g_tid_next++);
    emit(EV_ABS, ABS_MT_POSITION_X, px);
    emit(EV_ABS, ABS_MT_POSITION_Y, py);
    emit(EV_ABS, ABS_MT_PRESSURE, 200);
    emit(EV_KEY, BTN_TOUCH, 1);
    emit(EV_KEY, BTN_TOOL_FINGER, 1);
    emit_syn();
    g_slot_active[slot] = 1;
}

static void finger_move(int slot, int px, int py) {
    emit(EV_ABS, ABS_MT_SLOT, slot);
    emit(EV_ABS, ABS_MT_POSITION_X, px);
    emit(EV_ABS, ABS_MT_POSITION_Y, py);
    emit_syn();
}

static void finger_up(int slot) {
    emit(EV_ABS, ABS_MT_SLOT, slot);
    emit(EV_ABS, ABS_MT_TRACKING_ID, -1);
    g_slot_active[slot] = 0;
    if (!(g_slot_active[0] || g_slot_active[1] || g_slot_active[2])) {
        emit(EV_KEY, BTN_TOUCH, 0);
        emit(EV_KEY, BTN_TOOL_FINGER, 0);
    }
    emit_syn();
}

/* ---------- 语义动作 ---------- */
static void do_move(int dir) {
    if (dir < 0 || dir > 8) return;
    g_cur_dir = dir;
    if (dir == NRT_MOVE_STILL) { if (g_slot_active[0]) finger_up(0); return; }

    /* 8 向（landscape：x 右为 +，y 下为 +）
     * 斜向必须把半径除以 √2：否则直向推程 = r、斜向 = r*√2（1.414 倍），
     * 斜向被盘缘 clamp、直向吃不满，导致「斜着走比直着走快 30%」。
     * 除以 √2 后 8 向合成向量都恰好落在同一盘缘半径上 = 同速同角。 */
    static const int dx[8] = { 0,  1,  1,  1,  0, -1, -1, -1 };
    static const int dy[8] = {-1, -1,  0,  1,  1,  1,  0, -1 };
    int st = (dir == 0 || dir == 2 || dir == 4 || dir == 6);
    int rr = st ? nrt_stick_r : (int)(nrt_stick_r * 0.7071f + 0.5f);
    int lx = nrt_stick_cx + dx[dir] * rr;
    int ly = nrt_stick_cy + dy[dir] * rr;
    if (lx < 20) lx = 20; else if (lx > NRT_LOGIC_W - 20) lx = NRT_LOGIC_W - 20;
    if (ly < 20) ly = 20; else if (ly > NRT_LOGIC_H - 20) ly = NRT_LOGIC_H - 20;

    int px, py;
    if (!g_slot_active[0]) {
        nrt_logical_to_native(nrt_stick_cx, nrt_stick_cy, &px, &py);
        finger_down(0, px, py);              /* 先按中心，游戏才认这是摇杆 */
        usleep(20 * 1000);
        nrt_logical_to_native(lx, ly, &px, &py);
        finger_move(0, px, py);
    } else {
        nrt_logical_to_native(lx, ly, &px, &py);
        finger_move(0, px, py);
    }
}

static void do_btn_down(int b) {
    if (b < 0 || b >= NRT_NUM_BTN) return;
    int px, py;
    nrt_logical_to_native(nrt_btn_pos[b][0], nrt_btn_pos[b][1], &px, &py);
    if (g_slot_active[1]) finger_up(1);
    finger_down(1, px, py);
    g_cur_btn = b;
}

static void do_btn_up(void) {
    if (g_slot_active[1]) finger_up(1);
    g_cur_btn = -1;
}

/* ---------- 连招（划） ---------- */
/*
 * 侠隐江湖佐助的一、二技能都有「划普攻」「划奥义」派生：
 *   一技能点按 = 燎原之火；划普攻 = 踏焰追云纵；划奥义 = 燎原十八拍
 *   二技能点按 = 雷霆之光；划普攻 = 疾电穿云刺；划奥义 = 飞鸟折白梅
 *   奥义 划普攻 = 双剑齐鸣（进入强化状态）
 *
 * 「划」不是拖拽手势 —— 游戏判定的是「短时间内的两个独立点击」：
 * 先按下技能键并抬起，紧接着（几十到一百多毫秒内）按下另一个键。
 * 中间太快会丢帧，太慢就退化成两次独立技能。
 *
 *   do_pair(a, b, gap_ms)：点 a → 等 gap → 点 b
 */
static void do_pair(int a, int b, int gap_ms) {
    if (a < 0 || a >= NRT_NUM_BTN) return;
    if (b < 0 || b >= NRT_NUM_BTN) return;

    do_btn_down(a);
    usleep((useconds_t)g_hold_ms * 1000);
    do_btn_up();

    if (gap_ms < 10) gap_ms = 10;
    if (gap_ms > 600) gap_ms = 600;
    usleep((useconds_t)gap_ms * 1000);

    do_btn_down(b);
    usleep((useconds_t)g_hold_ms * 1000);
    do_btn_up();
}

static void do_aim(int lx, int ly) {
    int px, py;
    nrt_logical_to_native(lx, ly, &px, &py);
    if (!g_slot_active[2]) finger_down(2, px, py);
    else finger_move(2, px, py);
}

static void do_reset(void) {
    if (g_slot_active[2]) finger_up(2);
    if (g_slot_active[1]) finger_up(1);
    if (g_slot_active[0]) finger_up(0);
    g_cur_btn = -1; g_cur_dir = NRT_MOVE_STILL;
}

/* 执行长按派生：可选前置短按 → 间隔 → 长按目标键 hold_ms 毫秒
 *
 * 与 do_pair() 的区别只有一个：**第二个键按住不放**。而这个区别就是
 * 「短按派生」与「长按派生（含奥义）」的分界：c1a(17)=两个短按，
 * c1La(25)=一技能短+普攻长；ult_a(22)=一技能短+二技能长。 */
static void do_hold_act(int hi) {
    if (hi < 0 || hi >= NRT_NUM_HOLD) return;
    int pre  = nrt_hold_spec[hi][0];
    int btn  = nrt_hold_spec[hi][1];
    int hold = nrt_hold_spec[hi][2];
    int gap  = nrt_hold_spec[hi][3];

    if (pre >= 0) {
        do_btn_down(pre);
        usleep((useconds_t)g_hold_ms * 1000);
        do_btn_up();
        usleep((useconds_t)gap * 1000);
    }
    do_btn_down(btn);
    usleep((useconds_t)hold * 1000);
    do_btn_up();
}

/* 执行单个动作索引（0..26），move / 单键 / 连招（双短按）/ 长按派生 分开处理 */
static void do_index(int best) {
    if (best < 0 || best >= NRT_NUM_SLOTS) return;
    if (best < NRT_NUM_MOVE) {                 /* 0..7 摇杆方向 */
        do_move(best);
        do_btn_up();
    } else if (best == NRT_MOVE_STILL) {       /* 8 静止 */
        do_move(NRT_MOVE_STILL);
        do_btn_up();
    } else if (best < NRT_FIRST_COMBO) {       /* 9..16 单键（8 个按钮） */
        int b = best - (NRT_NUM_MOVE + 1);
        do_btn_down(b);
        usleep((useconds_t)g_hold_ms * 1000);
        do_btn_up();
    } else if (best < NRT_FIRST_HOLD) {        /* 17..21 连招（划，两个短按） */
        int ci = best - NRT_FIRST_COMBO;
        do_pair(nrt_combo_pair[ci][0], nrt_combo_pair[ci][1], NRT_PAIR_GAP_MS);
    } else {                                   /* 22..26 长按派生（含三种奥义） */
        do_hold_act(best - NRT_FIRST_HOLD);
    }
}

/* act1 <index>：直接给动作索引，PC 侧模型输出 argmax 后用这个 */
static void do_act1(int idx) { do_index(idx); }

/* act <15 floats>：取最大者执行 */
static void do_act(char **tok, int n) {
    if (n < NRT_NUM_SLOTS) return;
    int best = 0; float bv = -1e9f;
    for (int i = 0; i < NRT_NUM_SLOTS; i++) {
        float v = (float)atof(tok[i]);
        if (v > bv) { bv = v; best = i; }
    }
    do_index(best);
}

static void print_probe(void) {
    printf("panel=%dx%d logic=%dx%d rot=%d stick=(%d,%d,r=%d) active=%d%d%d dir=%d btn=%d hold=%d\n",
           NRT_PANEL_W, NRT_PANEL_H, NRT_LOGIC_W, NRT_LOGIC_H, NRT_ROTATION,
           nrt_stick_cx, nrt_stick_cy, nrt_stick_r,
           g_slot_active[0], g_slot_active[1], g_slot_active[2], g_cur_dir, g_cur_btn, g_hold_ms);
    for (int i = 0; i < NRT_NUM_BTN; i++)
        printf("btn%d=(%d,%d)\n", i, nrt_btn_pos[i][0], nrt_btn_pos[i][1]);
    fflush(stdout);
}

/* 执行一行指令；返回 1 = 继续，0 = 退出 */
static int handle_line(char *line) {
    size_t len = strlen(line);
    while (len > 0 && (line[len - 1] == '\n' || line[len - 1] == '\r' || line[len - 1] == ' '))
        line[--len] = 0;
    if (len == 0) return 1;

    char *tok[40]; int n = 0;
    for (char *p = strtok(line, " \t"); p && n < 40; p = strtok(NULL, " \t")) tok[n++] = p;
    if (n == 0) return 1;

    const char *c = tok[0];
    if (!strcmp(c, "quit") || !strcmp(c, "q")) { do_reset(); return 0; }
    else if (!strcmp(c, "probe")) print_probe();
    else if (!strcmp(c, "move") && n >= 2) do_move(atoi(tok[1]));
    else if (!strcmp(c, "hold") && n >= 2) do_btn_down(atoi(tok[1]));
    else if (!strcmp(c, "release")) do_btn_up();
    else if (!strcmp(c, "aimup")) { if (g_slot_active[2]) finger_up(2); }
    else if (!strcmp(c, "tap") && n >= 2) {
        do_btn_down(atoi(tok[1]));
        usleep((useconds_t)g_hold_ms * 1000);
        do_btn_up();
    }
    else if (!strcmp(c, "combo") && n >= 3) {
        do_btn_down(atoi(tok[1]));
        usleep((useconds_t)atoi(tok[2]) * 1000);
        do_btn_up();
    }
    /* holdact <0..4> —— 直接触发长按派生之一（22..26 的裸入口，便于标定）
     *   0 = 一技能短 → 二技能长 900ms   （奥义 A，扣 4 点）
     *   1 = 二技能长 900ms             （奥义 B，扣 4 点）
     *   2 = 三技能短 → 二技能长 1200ms  （奥义 C，扣 4 点）
     *   3 = 一技能短 → 普攻长按         （c1La，不扣点）
     *   4 = 三技能短 → 普攻长按         （c3La，不扣点）
     * 注意：`hold` 已被「按下某键不放」占用，所以这里叫 holdact。 */
    else if (!strcmp(c, "holdact") && n >= 2) {
        do_hold_act(atoi(tok[1]));
    }
    /* pair <a> <b> [gap_ms] —— 两个按钮快速连点（"划"式派生技） */
    else if (!strcmp(c, "pair") && n >= 3) {
        int gap = (n >= 4) ? atoi(tok[3]) : 80;
        do_pair(atoi(tok[1]), atoi(tok[2]), gap);
    }
    /* seq <a> <b> <c> ... —— 连续多个按钮，用默认间隔 */
    else if (!strcmp(c, "seq") && n >= 2) {
        int gap = (n >= 2) ? 80 : 80;
        for (int i = 1; i < n; i++) {
            int b = atoi(tok[i]);
            if (b < 0 || b >= NRT_NUM_BTN) continue;
            do_btn_down(b);
            usleep((useconds_t)g_hold_ms * 1000);
            do_btn_up();
            if (i < n - 1) usleep((useconds_t)gap * 1000);
        }
    }
    else if (!strcmp(c, "aim") && n >= 3) do_aim(atoi(tok[1]), atoi(tok[2]));
    else if (!strcmp(c, "act1") && n >= 2) do_act1(atoi(tok[1]));
    else if (!strcmp(c, "act")) do_act(tok + 1, n - 1);
    /* 标定用：直接给面板原生坐标，绕过 nrt_logical_to_native */
    else if (!strcmp(c, "rawdown") && n >= 3) {
        int px = atoi(tok[1]), py = atoi(tok[2]);
        int slot = (n >= 3) ? 2 : 2;
        if (g_slot_active[slot]) finger_up(slot);
        finger_down(slot, px, py);
        NRT_LOGI("rawdown slot%d panel(%d,%d)", slot, px, py);
    }
    else if (!strcmp(c, "rawmove") && n >= 3) {
        if (g_slot_active[2]) finger_move(2, atoi(tok[1]), atoi(tok[2]));
    }
    else if (!strcmp(c, "rawup")) { if (g_slot_active[2]) finger_up(2); }
    else if (!strcmp(c, "map") && n >= 2) {
        nrt_map_mode = (!strcmp(tok[1], "scale")) ? NRT_MAP_SCALE : NRT_MAP_ROT90;
        NRT_LOGI("map=%s", nrt_map_mode == NRT_MAP_SCALE ? "scale" : "rot90");
    }
    else if (!strcmp(c, "rawtap") && n >= 3) {
        int px = atoi(tok[1]), py = atoi(tok[2]);
        int ms = (n >= 4) ? atoi(tok[3]) : 60;
        if (g_slot_active[2]) finger_up(2);
        finger_down(2, px, py);
        usleep((useconds_t)ms * 1000);
        finger_up(2);
        NRT_LOGI("rawtap panel(%d,%d) %dms", px, py, ms);
    }
    else if (!strcmp(c, "setbtn") && n >= 4) {
        int i = atoi(tok[1]);
        if (i >= 0 && i < NRT_NUM_BTN) {
            nrt_btn_pos[i][0] = atoi(tok[2]);
            nrt_btn_pos[i][1] = atoi(tok[3]);
            NRT_LOGI("setbtn %d -> (%d,%d)", i, nrt_btn_pos[i][0], nrt_btn_pos[i][1]);
        }
    }
    else if (!strcmp(c, "setstick") && n >= 4) {
        nrt_stick_cx = atoi(tok[1]); nrt_stick_cy = atoi(tok[2]); nrt_stick_r = atoi(tok[3]);
        NRT_LOGI("setstick -> (%d,%d,r=%d)", nrt_stick_cx, nrt_stick_cy, nrt_stick_r);
    }
    else if (!strcmp(c, "reset")) do_reset();
    else NRT_LOGE("unknown cmd: %s", c);
    return 1;
}

/* ---------- unix 域套接字通道 ---------- */
static int sock_listen(const char *path) {
    unlink(path);
    int s = socket(AF_UNIX, SOCK_STREAM, 0);
    if (s < 0) { NRT_LOGE("socket: %s", strerror(errno)); return -1; }
    struct sockaddr_un addr;
    memset(&addr, 0, sizeof(addr));
    addr.sun_family = AF_UNIX;
    snprintf(addr.sun_path, sizeof(addr.sun_path), "%s", path);
    if (bind(s, (struct sockaddr *)&addr, sizeof(addr)) < 0) {
        NRT_LOGE("bind %s: %s", path, strerror(errno)); close(s); return -1;
    }
    chmod(path, 0666);
    if (listen(s, 8) < 0) { NRT_LOGE("listen: %s", strerror(errno)); close(s); return -1; }
    return s;
}

static int serve_sock(int ls) {
    char buf[8192];
    for (;;) {
        int c = accept(ls, NULL, NULL);
        if (c < 0) { if (errno == EINTR) continue; return 1; }
        /* 一次连接可能带多行；读到 EOF 即处理完这批 */
        size_t used = 0;
        for (;;) {
            ssize_t r = read(c, buf + used, sizeof(buf) - used - 1);
            if (r <= 0) break;
            used += (size_t)r;
            if (used >= sizeof(buf) - 1) break;
            /* 边读边处理完整行，保证低延迟 */
            char *start = buf;
            char *nl;
            while ((nl = memchr(start, '\n', used - (size_t)(start - buf))) != NULL) {
                *nl = 0;
                int keep = handle_line(start);
                start = nl + 1;
                if (!keep) { close(c); return 0; }
            }
            size_t rest = used - (size_t)(start - buf);
            memmove(buf, start, rest);
            used = rest;
        }
        if (used > 0) {
            buf[used] = 0;
            if (!handle_line(buf)) { close(c); return 0; }
        }
        close(c);
    }
}

/* ---------- TCP 通道（adb forward 用，避免每条命令起一个 adb 进程）---------- */
static int tcp_listen(int port) {
    int s = socket(AF_INET, SOCK_STREAM, 0);
    if (s < 0) { NRT_LOGE("tcp socket: %s", strerror(errno)); return -1; }
    int on = 1;
    setsockopt(s, SOL_SOCKET, SO_REUSEADDR, &on, sizeof(on));
    struct sockaddr_in a;
    memset(&a, 0, sizeof(a));
    a.sin_family = AF_INET;
    a.sin_addr.s_addr = htonl(INADDR_LOOPBACK);
    a.sin_port = htons((uint16_t)port);
    if (bind(s, (struct sockaddr *)&a, sizeof(a)) < 0) {
        NRT_LOGE("tcp bind %d: %s", port, strerror(errno)); close(s); return -1;
    }
    if (listen(s, 8) < 0) { NRT_LOGE("tcp listen: %s", strerror(errno)); close(s); return -1; }
    return s;
}

/* 与 serve_sock 同样的行协议，只是走 TCP */
static int serve_tcp(int ls) {
    char buf[8192];
    for (;;) {
        int c = accept(ls, NULL, NULL);
        if (c < 0) { if (errno == EINTR) continue; return 1; }
        size_t used = 0;
        for (;;) {
            ssize_t r = read(c, buf + used, sizeof(buf) - used - 1);
            if (r <= 0) break;
            used += (size_t)r;
            if (used >= sizeof(buf) - 1) break;
            char *start = buf;
            char *nl;
            while ((nl = memchr(start, 10, used - (size_t)(start - buf))) != NULL) {
                *nl = 0;
                int keep = handle_line(start);
                start = nl + 1;
                if (!keep) { close(c); return 0; }
            }
            size_t rest = used - (size_t)(start - buf);
            memmove(buf, start, rest);
            used = rest;
        }
        if (used > 0) {
            buf[used] = 0;
            if (!handle_line(buf)) { close(c); return 0; }
        }
        close(c);
    }
}

/* ---------- 主循环 ---------- */
int main(int argc, char **argv) {
    int probe_only = 0;
    int tcp_port = 0;
    const char *sock_path = NULL;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--hold-ms") && i + 1 < argc) g_hold_ms = atoi(argv[++i]);
        else if (!strcmp(argv[i], "--probe")) probe_only = 1;
        else if (!strcmp(argv[i], "--sock") && i + 1 < argc) sock_path = argv[++i];
        else if (!strcmp(argv[i], "--tcp") && i + 1 < argc) tcp_port = atoi(argv[++i]);
    }

    signal(SIGPIPE, SIG_IGN);
    g_fd = uinput_setup();
    if (g_fd < 0) return 2;

    NRT_LOGI("nrtact %s ready (uinput, panel %dx%d, logic %dx%d, rot %d)",
             NRT_VERSION, NRT_PANEL_W, NRT_PANEL_H, NRT_LOGIC_W, NRT_LOGIC_H, NRT_ROTATION);
    NRT_LOGI("protocol: move/hold/release/tap/aim/aimup/act/act1/ult/combo/pair/seq/setbtn/setstick/raw*/probe/reset/quit");
    print_probe();

    if (probe_only) {
        ioctl(g_fd, UI_DEV_DESTROY);
        close(g_fd);
        return 0;
    }

    if (tcp_port > 0) {
        int ls = tcp_listen(tcp_port);
        if (ls < 0) { ioctl(g_fd, UI_DEV_DESTROY); close(g_fd); return 3; }
        NRT_LOGI("listening on tcp 127.0.0.1:%d", tcp_port);
        serve_tcp(ls);
        close(ls);
    } else if (sock_path) {
        int ls = sock_listen(sock_path);
        if (ls < 0) { ioctl(g_fd, UI_DEV_DESTROY); close(g_fd); return 3; }
        NRT_LOGI("listening on unix sock %s", sock_path);
        serve_sock(ls);
        close(ls);
        unlink(sock_path);
    } else {
        char *line = NULL; size_t cap = 0;
        ssize_t len;
        while ((len = getline(&line, &cap, stdin)) > 0) {
            if (!handle_line(line)) break;
        }
        free(line);
    }

    do_reset();
    ioctl(g_fd, UI_DEV_DESTROY);
    close(g_fd);
    NRT_LOGI("nrtact bye");
    return 0;
}
