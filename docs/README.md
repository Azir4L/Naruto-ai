# 火影忍者手游 自动战斗 AI —— 项目说明

> 目标设备：MuMu Player 12（Android 15，x86_64 + Houdini，KernelSU root）
> 游戏：`com.tencent.KiHan` v1.79.79.9（Unity + il2cpp + xLua）
> 面板：1440x2560（portrait）；游戏画面：2560x1440（landscape，rotation=1）

## 这套东西包含什么

```
naruto-ai/
├── device/                 # 设备侧（C，用 NDK 交叉编译成静态二进制）
│   ├── common/nrt.h        #   公共定义：坐标换算 / 动作空间 / 观测结构 / 日志
│   ├── common/nrt.c        #   公共实现：时钟 / 完整读写
│   ├── nrtact.c            #   ★ uinput 虚拟多点触控守护（socket 控制）
│   ├── nrtcap.c            #   ★ 屏幕采集（screencap → 160x90 RGB → bin）
│   ├── nrtmem.c            #   内存读取（/proc/pid/mem，找 il2cpp 基址/扫 float）
│   ├── nrtctl.c            #   socket 客户端（给 nrtact 发一行命令）
│   └── build.sh            #   NDK 交叉编译脚本
├── tools/                  # PC 侧（Python）
│   ├── nrt_state.py        #   ★ 状态提取（血量/能量/技能CD/位置/朝向）
│   ├── calibrate_touch.py  #   触摸坐标标定（4 种 rotation 打分）
│   ├── find_buttons.py     #   技能按钮圆心检测
│   ├── verify_input.py     #   采集 bin 的逐帧差分可视化
│   └── replay.py           #   bin → npz 转换
├── train/                  # 训练（PyTorch）
│   ├── dataset.py
│   ├── model.py
│   ├── train_bc.py         #   行为克隆：学人类/脚本的示范
│   └── export_onnx.py
├── runtime/                # 运行时（PC 侧闭环 / 设备侧 nrtai.so）
│   ├── agent.py            #   PC 主循环：抓图→推理→注入
│   └── recorder.py         #   录制示范数据
└── docs/                   # 本文档
```

## 快速开始

### 1. 编译设备侧二进制（在云端 Linux，有 NDK）

```bash
# 云端已备好 NDK：/opt/android-ndk-dl/android-ndk-r27c
scp -r device root@HOST:/opt/nrbuild/
ssh root@HOST 'cd /opt/nrbuild/device && sh build.sh'
scp -r root@HOST:/opt/nrbuild/device/bin .
```

### 2. 部署到模拟器

```bash
export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*"   # Git Bash 必须
A="adb -s 127.0.0.1:16416"

$A push dist/bin/x86_64/nrtact /data/local/tmp/nrtact
$A push dist/bin/x86_64/nrtcap /data/local/tmp/nrtcap
$A push dist/bin/x86_64/nrtctl /data/local/tmp/nrtctl

$A shell "su -c 'chmod 755 /data/local/tmp/nrt*'"
```

### 3. 启动触控守护

```bash
$A shell "su -c 'pkill -x nrtact; sleep 0.5; rm -f /data/local/tmp/nrt.sock; \
  setsid /data/local/tmp/nrtact --sock /data/local/tmp/nrt.sock \
  </dev/null >/data/local/tmp/act.log 2>&1 & echo restarted'"

$A shell "su -c 'head -1 /data/local/tmp/act.log'"
# 应输出：[nrt] nrtact 1.3.0 ready (uinput, panel 1440x2560, logic 2560x1440, rot 1)
```

### 4. 下发动作验证

```bash
$A shell "su -c '/data/local/tmp/nrtctl \"move 2\"'"   # 向右跑
$A shell "su -c '/data/local/tmp/nrtctl \"tap 0\"'"    # 普攻
$A shell "su -c '/data/local/tmp/nrtctl \"probe\"'"    # 打印当前标定
```

## 关键技术事实（踩过的坑，别再踩）

### 坐标映射：rot90

```
panel(px,py)  ←→  display(lx,ly)   [游戏横屏 2560x1440，面板 1440x2560]

逻辑 → 面板:  px = (1440-1) - ly      py = lx
面板 → 逻辑:  lx = py                 ly = (1440-1) - px
```

**踩过的坑**：早期写成 `py = (2560-1) - lx`（用错常量），所有触摸 y 偏 1120px 全落到屏幕外，
表现是「uinput 设备注册成功、dumpsys 显示正常，但游戏完全没反应」。

### uinput 设备必须满足

1. `absmin/absmax` 要写进 `struct uinput_user_dev`（老写法），只靠 `UI_ABS_SETUP` 会静默失败
2. **只能设 `INPUT_PROP_DIRECT`**，加 `INPUT_PROP_POINTER` 会被 InputReader 当成
   Touchpad 处理（`Classes: TOUCH|TOUCH_MT|BATTERY|TOUCHPAD`），坐标不进窗口

验证：`dumpsys input` 里应看到 `Classes: TOUCH | TOUCH_MT | BATTERY` +
`Touch Input Mapper (mode - DIRECT)` + `DeviceType: TOUCH_SCREEN`。

### 控制通道

`nrtact` 用 **unix 域套接字**（`--sock /data/local/tmp/nrt.sock`）。
FIFO 不可用 —— 写端一退出就 EOF，守护直接退出。

启动必须 `setsid` + `</dev/null` + 重定向，否则 adb shell 一退出进程就被杀。

### 进程管理

`pkill -f nrtact` 会**杀掉自己所在的 `su -c` shell**（命令行含 "nrtact"）。
必须用 `pkill -x nrtact`。

### Git Bash 路径转换

`adb pull /sdcard/x` 会被 MSYS 改写成 Windows 路径。必须
`export MSYS_NO_PATHCONV=1 MSYS2_ARG_CONV_EXCL="*"`。

## 动作空间（15 维，与训练侧必须一致）

| 索引 | 含义 | 参数 |
|---|---|---|
| 0..7 | 摇杆 8 向（N/NE/E/SE/S/SW/W/NW） | — |
| 8 | 静止（松开摇杆） | — |
| 9 | 普攻 | — |
| 10 | 技能1（蓝色雷遁） | — |
| 11 | 技能2（红环·防御/增益） | — |
| 12 | 技能3（紫色漩涡·高伤） | — |
| 13 | 替身 | — |
| 14 | 备用（预留闪现/闪避） | — |

按钮坐标（landscape 逻辑，2026-11-01 全部经 tap 实测验证）：

| 索引 | 坐标 | 验证效果 |
|---|---|---|
| 0 普攻 | (2340, 1200) | 打出 25446 伤害 |
| 1 技能1 | (2285, 900) | 触发「打!」连招提示 |
| 2 技能2 | (2013, 1070) | 屏幕显示「防御力提升100%」 |
| 3 技能3 | (2115, 1285) | 打出 167284 伤害 |
| 4 替身 | (1682, 1255) | 卷轴圆按钮 |
| 摇杆 | (400, 1120) r=150 | 角色实际移动 |

## 状态观测

`tools/nrt_state.py` 提取（纯 numpy，无模型）：

| 字段 | 含义 | 实测精度 |
|---|---|---|
| `hp_self` / `hp_opp` | 血条填充比例 | 对手掉血 0.976→0.853→0.752 能准确跟踪 |
| `chakra_self` | 紫色能量条填充比 | 释放技能后 0.90→0.54 |
| `chakra_opp` | 对手 4 枚橙色菱形数 | 0..4 |
| `btn_cd` | 5 个按钮的可用/冷却 | 黄字倒计时 + 灰雾遮罩双判据 |
| `self_pos` / `opp_pos` | 归一化脚底坐标 | 移动后 0.49→0.68→0.76 |
| `dist` / `facing` / `approach` | 距离、朝向、追击方向 | 由位置推出 |

## 数据格式

采集文件（`nrtcap --out`）：

```
[u32 magic = 0x4E525431 "NRT1"]
[u32 w = 160] [u32 h = 90] [u32 c = 3]
repeated:
  [u64 ts_us]              # CLOCK_MONOTONIC 微秒
  [160*90*3 bytes]         # RGB888，行优先
```

## 性能实测

| 项 | 数值 |
|---|---|
| `screencap` 设备内 | ~0.13 s |
| `nrtcap` 完整采集循环（含下采样） | **7.1 fps**（28 帧 / 3.96 s，0 失败） |
| `nrtctl` socket 往返 | < 10 ms |
| uinput 注入延迟 | 一帧内（< 16 ms 生效） |

采集上限来自 `screencap` 本身（fork + 读 14MB raw），不是下采样。
要更高帧率需要走 `SurfaceControl`/`MediaProjection` 或直接 hook Unity 渲染。

## 当前进度

- [x] 设备探测（ABI / root / 输入设备 / 屏幕 / 游戏包名）
- [x] NDK 交叉编译链（云端）
- [x] `nrtact` uinput 注入守护（含坐标标定）
- [x] `nrtcap` 屏幕采集
- [x] `nrtmem` 内存读（metadata 加密，il2cpp 符号暂不可用）
- [x] 状态提取（血量/能量/按钮/位置）
- [x] 动作空间验证（6 个按钮全部实测有效）
- [ ] 示范录制 + 行为克隆训练
- [ ] ONNX 导出 + 设备侧 `libnrtai.so` 推理
- [ ] 自对弈 / 强化学习

## 反作弊说明

游戏**没有 ACE**（无 `libACE.so` / `libanogs.so`），但有腾讯 TP 组件
`libtersafe.so` / `libtprt.so`。当前方案：
- 不 patch 游戏 so、不注入进程
- 走标准 Android 输入子系统（uinput）+ 标准截图 API（screencap）
- 内存读取仅用于分析，不参与实时决策

这属于「外置辅助操作」范畴，不触碰游戏进程内存写或代码签名。
