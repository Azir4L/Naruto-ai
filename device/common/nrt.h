/*
 * nrt.h — naruto-ai 设备侧公共定义
 *
 * 目标设备：MuMu Player 12 (Android 15, x86_64, KernelSU root)
 * 游戏：com.tencent.KiHan  v1.79.79.9 (Unity + il2cpp + xlua)
 * 屏幕：1440x2560 原生（portrait），游戏内 landscape 2560x1440
 *
 * 坐标约定（重要）：
 *   注入走 uinput 虚拟触摸屏，absinfo 与物理屏 /dev/input/event4 完全一致
 *   (ABS_MT_POSITION_X 0..1440, ABS_MT_POSITION_Y 0..2560)。
 *   写进去的是 **原生 portrait 坐标**，Android InputReader 会根据 display rotation
 *   自动旋转到 landscape。逻辑坐标 -> 原生坐标的换算见 nrt_logical_to_native()。
 */
#ifndef NRT_H
#define NRT_H

#include <stdint.h>
#include <stddef.h>
#include <stdio.h>
#include <sys/types.h>

#define NRT_VERSION "1.7.0"

/* ---------- 屏幕与逻辑坐标 ---------- */
#define NRT_PANEL_W   1440   /* 原生 portrait 宽（=ABS_MT_POSITION_X max） */
#define NRT_PANEL_H   2560   /* 原生 portrait 高（=ABS_MT_POSITION_Y max） */
#define NRT_LOGIC_W   2560   /* 游戏 landscape 逻辑宽 */
#define NRT_LOGIC_H   1440   /* 游戏 landscape 逻辑高 */
#define NRT_ROTATION  1      /* DisplayInfo rotation（1 = 90°） */

/* rotation=1（ROTATION_90）：landscape 逻辑 (lx,ly) -> portrait 面板 (px,py)
 *
 *   px = (PANEL_W-1) - ly      （逻辑 y 越往下，面板 x 越小）
 *   py = lx                    （逻辑 x 越往右，面板 y 越大）
 *
 * 反向：逻辑 x = 面板 y，逻辑 y = (PANEL_W-1) - 面板 x。
 *
 * 该映射由 5 点视觉标定确认（tools/calibrate_touch.py，用「指针位置」覆盖层
 * 的十字线交点作真值，rot90 假设 4/5 点误差 0，其余三种 rotation 误差 900~10000）：
 *   panel( 200, 400) -> display( 400,1239)
 *   panel(1200, 400) -> display( 400, 239)
 *   panel( 200,2100) -> display(2100, 760)
 *   panel(1200,2100) -> display(2100, 239)
 *   panel( 720,1280) -> display(1280, 719)
 *
 * 注意常量：翻转项用的是 PANEL_W-1 = 1439，不是 PANEL_H-1 = 2559。
 * 用错会让所有坐标在 y 轴偏 1120px（早期版本踩过这个坑，触摸全部落到屏幕外）。
 */
#define NRT_MAP_ROT90  0   /* MuMu Player 12：面板 portrait + rotation=1 */
#define NRT_MAP_SCALE  1   /* 雷电 LDPlayer：ROT_0 纯缩放（raw 1439x2559 -> 显示 2560x1440）*/

extern int nrt_map_mode;   /* 由 nrtact --map 设置，默认 ROT90 */

static inline void nrt_logical_to_native(int lx, int ly, int *px, int *py) {
    if (lx < 0) lx = 0; else if (lx > NRT_LOGIC_W - 1) lx = NRT_LOGIC_W - 1;
    if (ly < 0) ly = 0; else if (ly > NRT_LOGIC_H - 1) ly = NRT_LOGIC_H - 1;
    if (nrt_map_mode == NRT_MAP_SCALE) {
        /* 雷电：raw X 0..1439 -> display X 0..2559（x1.7778）
         *       raw Y 0..2559 -> display Y 0..1439（x0.5625）
         *   => px = lx * PANEL_W / LOGIC_W ,  py = ly * PANEL_H / LOGIC_H
         */
        *px = (int)((long)lx * NRT_PANEL_W / NRT_LOGIC_W);
        *py = (int)((long)ly * NRT_PANEL_H / NRT_LOGIC_H);
        if (*px > NRT_PANEL_W - 1) *px = NRT_PANEL_W - 1;
        if (*py > NRT_PANEL_H - 1) *py = NRT_PANEL_H - 1;
    } else {
        *px = (NRT_PANEL_W - 1) - ly;
        *py = lx;
    }
}

static inline void nrt_native_to_logical(int px, int py, int *lx, int *ly) {
    if (nrt_map_mode == NRT_MAP_SCALE) {
        *lx = (int)((long)px * NRT_LOGIC_W / NRT_PANEL_W);
        *ly = (int)((long)py * NRT_LOGIC_H / NRT_PANEL_H);
    } else {
        *lx = py;
        *ly = (NRT_PANEL_W - 1) - px;
    }
}

/* ---------- 动作空间（与 PC 训练侧必须一致）----------
 *
 * 索引 0..7   摇杆 8 向
 * 索引 8      静止
 * 索引 9..14  单键：普攻 / 一技能 / 二技能 / 三技能(奥义) / 替身 / 备用
 * 索引 15..19 连招：所谓「划」= 极短间隔内的两次独立点击（不是拖拽手势）
 *
 * 技能编号（用户确认）：从最底下那个图标开始，顺时针依次是一二三技能。
 *   一技能 = 最下方紫色漩涡 (2115,1285)
 *   二技能 = 左侧红环头像   (2013,1070)
 *   三技能 = 上方蓝色雷遁   (2285, 900)  ← 即奥义位
 *
 * 连招语义取自官方忍者站与攻略（宇智波佐助「侠隐江湖」）：
 *   15 一技能 划 普攻   = 踏焰追云纵（踢火剑突进 + 天照灼烧）
 *   16 一技能 划 三技能 = 燎原十八拍（格挡反打）
 *   17 二技能 划 普攻   = 疾电穿云刺（位移 + 雷剑钉地）
 *   18 二技能 划 三技能 = 飞鸟折白梅（高速位移上挑，可空中接普攻）
 *   19 三技能 划 普攻   = 双剑齐鸣（进入强化状态）
 */
#define NRT_NUM_MOVE      8      /* 摇杆 8 向，索引 0..7 */
#define NRT_MOVE_STILL    8      /* 索引 8 = 静止 */
#define NRT_NUM_BTN       8      /* 0=普攻 1=一技能(紫漩涡) 2=二技能(红环) 3=三技能/奥义(蓝雷) 4=替身 5=备用 6=通灵 7=密卷 */
#define NRT_NUM_COMBO     5      /* 17..21 五个派生连招（两个短按） */
#define NRT_FIRST_COMBO   (NRT_NUM_MOVE + 1 + NRT_NUM_BTN)   /* 17 */
#define NRT_NUM_HOLD      5      /* 22..26 五个长按派生（含三种奥义） */
#define NRT_FIRST_HOLD    (NRT_FIRST_COMBO + NRT_NUM_COMBO)  /* 22 */
#define NRT_NUM_SLOTS     (NRT_FIRST_HOLD + NRT_NUM_HOLD)    /* 27 */
#define NRT_PAIR_GAP_MS   120    /* 「划」的默认间隔（实测 90~160 都能触发） */
#define NRT_MAX_FINGERS   3

/* 连招表：{起始按钮, 目标按钮}。顺序必须与 PC 侧 COMBO_PAIRS 一致。
 * 2026-11-03 用户纠正：「飞鸟折白梅是三划二，燎原十八拍是一划二」
 *   18 = 一技能(1) → 二技能(2)   燎原十八拍
 *   20 = 三技能(3) → 二技能(2)   飞鸟折白梅
 */
static const int nrt_combo_pair[NRT_NUM_COMBO][2] = {
    {1, 0},   /* 17 一技能 → 普攻     踏焰追云纵 */
    {1, 2},   /* 18 一技能 → 二技能   燎原十八拍 */
    {2, 0},   /* 19 二技能 → 普攻     疾电穿云刺 */
    {3, 2},   /* 20 三技能 → 二技能   飞鸟折白梅 */
    {3, 0},   /* 21 三技能 → 普攻     双剑齐鸣 */
};

/* ★★ 长按派生动作（22..26）—— 「短按」与「长按」是两个不同动作
 *
 * 用户 2026-11-07 口述（原文）：
 *   「侠影佐助奥义有三种释放方式，每种都不一样：c1加c2长按(向前抓取，可接c3)；
 *     c2长按（不可接技能)；c3加c2长按(出伤最快，不可接)」
 *   「c3c2和c3a都不会消耗奥义点，这两技能都只能算是三技能的派生形式」
 *   「侠影佐助c1a和c1长按a释放形式不同，c3a和c3长按a也不同，
 *     本质就是c1a后摇阶段可以再接平a派生」
 *   「奥义斩杀下局开局奥义点加一，训练场没有」
 *
 * 由此确立两条工程事实：
 *   1. 「长按第二键」不是奥义的专属语法，**短按/长按是两种不同的派生**——
 *      一技能划普攻(c1a, 17) 与「一技能 + 长按普攻」(25) 是两个不同招式；
 *      三技能划普攻(c3a, 21) 与「三技能 + 长按普攻」(26) 同理。
 *   2. 只有「第二键长按**二技能**」那三种才是奥义，各扣 **4 奥义点**。
 *      `do_pair()` 只做 55 ms 短按，表达不出长按，所以必须独立成槽。
 *
 * 实测确认（2026-11-07 22:05，训练场，宇佐助[侠隐江湖] vs 迪达拉，`runtime/ult_test2.py`/`ult_test3.py`）：
 *   A) c1 短 + c2 长 900ms    orbs 4→0  Δ=-4   ← 奥义（向前抓取）
 *   D) c3 短 + c2 长 1200ms   orbs 4→0  Δ=-4   ← 奥义（出伤最快）
 *   单独 c2 短 / c2 长 / c3 短 / c3c2 / c3a  全部 Δ=0（不扣点）
 *
 * nrt_hold_spec[i] = {前置短按键(-1=无), 长按键, 长按毫秒, 前置与长按之间的间隔毫秒, 是否奥义}
 *   末位 is_ult 只用于日志/上层闸门提示（奥义要 4 点，长按派生不要）。
 */
#define NRT_HOLD_MS       900
#define NRT_HOLD_GAP_MS   300
static const int nrt_hold_spec[NRT_NUM_HOLD][5] = {
    {1, 2,  900, 300, 1},   /* 22 ult_a：一技能短 → 二技能长 900ms   向前抓取，可接三技能 */
    {-1, 2, 900, 0,   1},   /* 23 ult_b：直接长按二技能               不可接技能 */
    {3, 2, 1200, 300, 1},   /* 24 ult_c：三技能短 → 二技能长 1200ms  出伤最快，不可接 */
    {1, 0,  900, 300, 0},   /* 25 c1La ：一技能短 → 普攻长按          与 c1a(17) 不同 */
    {3, 0,  900, 300, 0},   /* 26 c3La ：三技能短 → 普攻长按          与 c3a(21) 不同 */
};

/* 动作向量：15 个 0..1 的分数，设备侧 argmax 或采样 */
typedef struct {
    float slot[NRT_NUM_SLOTS];
} nrt_action_t;

/* ---------- 观测（状态）---------- */
#define NRT_FRAME_W   160    /* 送进 CNN 的下采样宽度 */
#define NRT_FRAME_H   90
#define NRT_FRAME_C   3
#define NRT_FRAME_PIX (NRT_FRAME_W * NRT_FRAME_H * NRT_FRAME_C)

/* 稀疏数值特征：双方血量/位置/技能冷却等 */
#define NRT_NUMERIC_DIM 32

typedef struct {
    uint8_t frame[NRT_FRAME_PIX];    /* RGB888, 160x90 */
    float   numeric[NRT_NUMERIC_DIM];
    int32_t seq;
    int64_t ts_us;
} nrt_obs_t;

/* ---------- 日志 ---------- */
#define NRT_LOGE(...) do { fprintf(stderr, "[nrt E] " __VA_ARGS__); fputc('\n', stderr); fflush(stderr); } while (0)
#define NRT_LOGI(...) do { fprintf(stdout, "[nrt] " __VA_ARGS__); fputc('\n', stdout); fflush(stdout); } while (0)

/* ---------- 工具（实现在 common/nrt.c）---------- */
int64_t nrt_now_us(void);
int     nrt_write_full(int fd, const void *buf, size_t len);
int     nrt_read_full(int fd, void *buf, size_t len);

/* ---------- 按钮布局（landscape 逻辑坐标，按 1440x2560 截图实测）---------- */
/* 由 nrtact 在运行时可用 "setbtn <i> <x> <y>" 覆盖，便于标定 */
extern int nrt_btn_pos[NRT_NUM_BTN][2];
extern int nrt_stick_cx, nrt_stick_cy, nrt_stick_r;

#endif /* NRT_H */
