"""火影忍者对决环境 —— Gymnasium 封装（对标 Shūkai 的 state quantification）

核心设计（按 Shūkai / 集海系统）：
  * 状态：手工量化的低维向量，而不是原始画面。画面只用来做观测层（可关）。
  * 动作：22 维宏动作（8 向移动 + still + 6 按钮 + 2 道具 + 5 连招），不是连续摇杆。
  * 掩码：能量不足禁技能、替身无点禁替身、冷却中禁连招。
  * 奖励：伤害交换 + 替身资源 + 查克拉效率 + 节奏惩罚（防后撤）+ 终局胜负。

设备链路：
  nrtact  --tcp 9701  动作注入（uinput 虚拟触摸屏）
  nrtcap  --tcp 9702  慢速 screencap 帧（不用于训练，仅调试）
  VideoStream          screenrecord+ffmpeg，~30-90fps 主观测通道

用法：
  py nrt_env.py --check                     # 自检：读一帧 + 打印状态
  py nrt_env.py --random-bench 300          # 随机策略跑 300 步看 reward 分布
"""
import argparse
import os
import sys
import time

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import nrt_actions as A

try:
    import gymnasium as gym
    from gymnasium import spaces
    HAVE_GYM = True
except Exception:  # pragma: no cover
    HAVE_GYM = False
    gym = object
    spaces = None

import nrt_obs
import nrt_ring
import field_norm as FN

# adb / 序列号统一由 adb_path 解析（环境变量 NRT_ADB/LD_ADB/ADB + 各模拟器安装位置）。
# 2026-11-17 MuMu 迁移：原来这里写死雷电路径 + emulator-5554，换模拟器就整批读不到。
from adb_path import find_adb as _find_adb, find_serial as _find_serial

# ---------------------------------------------------------------- 常量

# 状态向量维度（手工量化，全部归一化到 [0,1] 或 [-1,1]）
STATE_DIM = 24
# 像素读奥义点的最小间隔（秒）。band 截图实测 200~320 ms，10 Hz 决策下
# 每 8 拍读一次即可；调小会让单拍被截图拖慢，调大则奥义点变化延迟变长。
ORB_PX_INTERVAL = 0.8
STATE_KEYS = [
    "hp_self",          # 0  自己血量
    "hp_opp",           # 1  对手血量
    "hp_diff",          # 2  hp_self - hp_opp
    "chakra_self",      # 3  我方奥义点 / 4（2026-11-02 语义修正：用户 m09628
                        #    「我说的查克拉其实是奥义点」。来源=替身下方橙色小点）
    "chakra_opp",       # 4  对手奥义点 / 4（右上橙金菱形）
    "in_range",         # 5  是否进入命中窗口（dist < HIT_RANGE）
    "sub_ready",        # 6  替身可用 1/0（受击 + 有奥义点）
    "sub_cd",           # 7  替身剩余 CD 归一化（0=可用, 1=满 CD）
    "btn_attack",       # 8  普攻可用
    "btn_skill1",       # 9
    "btn_skill2",       # 10
    "btn_skill3",       # 11
    "btn_sub",          # 12
    "item_summon",      # 13 通灵可用
    "item_scroll",      # 14 密卷可用
    "self_x",           # 15 自己归一化 u（横向，按场地包围盒）
    "self_y",           # 16 自己归一化 v（地面纵深 = (y+z)/√2）
    "opp_x",            # 17 对手归一化 u
    "opp_y",            # 18 对手归一化 v
    "dist",             # 19 地面距离 / 场地对角线（DIST_NORM）
    "facing",           # 20 对手方位角 cos（1=正前方，-1=正后方）
    "rel_sin",          # 21 对手方位角 sin（左右连续量，替代旧的布尔 facing）
    "opp_protect",      # 22 对手保护将触发（暂无内存来源，恒 0）
    "no_hit_time",      # 23 多久没打中（归一化，节奏惩罚依据）
]

# 奖励权重（对齐 Shūkai 的 reward shaping）
R_DAMAGE_DEALT = 30.0     # 造成伤害
R_DAMAGE_TAKEN = -25.0    # 受到伤害
R_SUB_GOOD = 6.0          # 替身躲掉关键技能
R_SUB_WASTE = -3.0        # 空替
R_CHAKRA_HIT = 3.0        # 技能命中
R_CHAKRA_WASTE = -2.0     # 满能量空放技能
R_IDLE = -0.05            # 每步轻微存活惩罚
# 「长时间不交战」惩罚必须封顶到 -0.2/步（子 agent 硬结论：原 -1.5/步 累计可达
# 胜负奖励的 9.7 倍，会训出「无论如何都要出招」）。见 R_IDLE_CAP。
R_IDLE_LONG = -0.2        # 长时间不交战（节奏惩罚，防后撤）
R_IDLE_CAP = -0.2         # 单步节奏惩罚上限（硬约束）
ORC_MAX = 4
# ── 终局奖励（2026-11-09 从 ±200 降到 ±20）
#
# 证据（扫 .cap/*204910-cnfix3*.jsonl，7007 行 / 12 局）：
#   单步 reward 的分位 = [1% -0.25, 50% -0.05, 95% 2.16, 99% 16.94, 99.9% 204.36]
#   max 229.43 / >100 的只有 12 条（全是 hp_o 从 0.04~0.09 直接归零那一拍）
#   而普通步是 -0.05 → 终局比普通步高 **3 个数量级**。
# 后果：PPO --replay 实测 ret 涨到 +1309、vf 涨到 22809.69，advantage 完全失真；
#   值函数被少数几个终局样本主导，学不到「哪一拍在铺垫击杀」。
# 新尺度对照：11 局实测 sum=447 / G0=302（含 200 的终局），
#   降到 20 后 sum≈267 / G0≈122 —— 与「一局里累计伤害奖励 ~250」同量级，
#   终局不再是唯一的信号源。
# 上限依据：一局典型步数 500~1000，R_IDLE=-0.05 累计 -25~-50；
#   单次命中 R_DAMAGE_DEALT*0.1*10 = 30，一局 100+ 次命中累计几百。
R_WIN = 20.0
R_LOSE = -20.0
# 命中判定阈值：内存里血量是 int32（满血 3105960），1 单位 ≈ 3.2e-7。
# 实测相邻两拍的「假掉血」抖动是 0.0004 量级（≈1242 点血），
# 低于它的一律当噪声，否则会把 15 次抖动误记成 15 次命中（orb_tracker 会跟着多加点）。
HIT_EPS = 0.0015

# 命中窗口：dist 小于它时 v[5] 记 1（「这一拍有机会打中」）。
# 2026-11-04 修正：原值 0.34 来自 2026-11-02 的按钮实测，早于射程统计标定，
# 后来 range_stat.py 用 27 发样本统计出 skill1 reliable=1.8、skill3 reliable=0.9。
# 用 0.34 会让 v[5] 在 0.9~1.8 这段**实际能命中**的距离上恒为 0，
# 模型据此学到的「能否出手」判断被系统性地低估 5 倍。
# 现在取「所有技能里最短的可靠射程」= skill3 的 0.9，与 range_cal 保持一致。
HIT_RANGE = 0.90

# 距离归一化尺度：场地对角线长度。
# 2026-11-04 实测（field_bounds.py，8 向撞墙）：u 宽 15.48、v 深 2.78 →
#   对角线 = sqrt(15.48² + 2.78²) ≈ 15.73。
# 不用「裸 dist 直接 clip 到 1」——那样 1.0 身位以上的距离全都压成同一个值，
# 模型分不出「刚好差一点」和「隔了半个场地」。
def _diag_of(box):
    try:
        w = float(box["u_max"]) - float(box["u_min"])
        d = float(box["v_max"]) - float(box["v_min"])
        v = (w * w + d * d) ** 0.5
        return v if v > 1e-3 else 15.73
    except Exception:
        return 15.73


DIST_NORM = _diag_of(FN.BOX)

# 动作索引 → models/range_cal.json 里的键名（射程掩码用）
ACTION_RANGE_KEY = {
    A.ATTACK: "attack",
    A.SKILL1: "skill1",
    A.SKILL2: "skill2",
    A.SKILL3: "skill3",
    A.SUMMON: "summon",
    A.SCROLL: "scroll",
    # 连招射程用「起手技」的上界（连招第二段不改变触发距离）
    A.FIRST_COMBO + 0: "c1a",
    A.FIRST_COMBO + 1: "c1c2",
    A.FIRST_COMBO + 2: "c2a",
    A.FIRST_COMBO + 3: "c3c2",
    A.FIRST_COMBO + 4: "c3a",
}


def _num(x, default=None):
    """取有限浮点；nan/inf/None/非数一律返回 default。

    2026-11-04 修：`float(st.get("hp_self") or 0.0)` 遇到 nan 时 `or` 不会兜底
    （nan 是 truthy），nan 一路进 reward，再进 GAE，再进 backward —— 一次就
    把全部权重变成 nan。所有对外部读数的转换都必须走这里。
    """
    try:
        v = float(x)
    except Exception:
        return default
    if v != v or v in (float("inf"), float("-inf")):
        return default
    return v


def _clip01(x):
    """NaN 安全的 [0,1] 裁剪。

    原实现 `float(max(0.0, min(1.0, x)))` 对 nan 返回 **1.0**
    （min/max 与 nan 比较恒为 False，于是取第二个参数）。实测：
        >>> max(0.0, min(1.0, float("nan")))
        1.0
    坏坐标因此静默变成「距离最远 / 血量满」，不报错、不记录，污染整批数据。
    现在 nan 原样传出，由 obs_contract.check() 判坏帧、训练侧按掩码丢弃。
    """
    v = _num(x)
    if v is None:
        return float("nan")
    if v < 0.0:
        return 0.0
    if v > 1.0:
        return 1.0
    return v


class NrtEnv(gym.Env if HAVE_GYM else object):
    """火影忍者对决环境。

    一个 step = 一次动作注入 + 到下一帧观测。不做自动 reset（对局由训练场控制）。
    """

    metadata = {"render_modes": []}

    def __init__(self, frame_w=1280, frame_h=720, fps=15, video=True,
                 use_ring=True, max_steps=2000, log=None,
                 use_mem=True, orb_every=6, hz=10.0):
        super().__init__()
        self.fw, self.fh = frame_w, frame_h
        self.fps = fps
        self.video = video
        self.use_ring = use_ring
        self.max_steps = max_steps
        self.log = log or (lambda *a: None)
        # use_mem: 血量走 /proc/pid/mem（nrtread，~0.5ms）而不是截图画素
        # orb_every: 奥义点/光环每 N 步才截一次图（截图 200ms，不能每步都做）
        self.use_mem = use_mem
        self.orb_every = max(1, int(orb_every))
        # hz：决策频率。实测「下发 → 真正扣血」固定 500 ms（8/8 一致），
        # 所以要么串行等 500ms（2 Hz，太慢），要么流水线（见 nrt_rollout.collect_pipelined）。
        # 这里用「固定节拍 + 延迟归属」：每 1/hz 发一个动作，reward 归属到 lag 步之前。
        self.hz = max(0.5, float(hz))
        self.period = 1.0 / self.hz
        self.lag_steps = max(1, int(round(0.50 * self.hz)))   # 500ms / 166.7ms = 3
        self._hist = []          # [(t, action, hp_s, hp_o)] 供延迟归属
        self._nxt = None
        self._last_orbs = {"self": 4, "opp": 4}
        self._last_loc = {}
        # orb_source：奥义点事件驱动缓存（见 orb_source.py 顶部 15 条失败路线）
        self._orb_src = None
        self._orb_trk = None       # orb_tracker.OrbTracker（确定性计数器）
        self._hp_dirty = True      # 首次必读
        self._live = None          # 一帧内存快照（live_fast / live_read）
        self._fast = None          # live_fast.Fast 实例，一局一次 build
        self._pms = None           # ★ PVP：{'self':pm,'opp':pm}，由 wait_battle_fast 给出
        self._orb_px_t = -1e9      # 上次像素读奥义点的时刻（节流用，见 observe）

        if HAVE_GYM:
            self.action_space = spaces.Discrete(A.NUM_ACTIONS)
            self.observation_space = spaces.Box(
                low=-1.0, high=1.0, shape=(STATE_DIM,), dtype=np.float32)

        self.ext = nrt_obs.StateExtractor(frame_w, frame_h)
        self._cap = None
        self._vid = None
        self._act = None

        self.steps = 0
        self.prev_hp_self = None
        self.prev_hp_opp = None
        self.last_hit_t = None
        self.last_hurt_t = -1e9      # 最近一次「我方掉血」的时刻（替身只能受击时释放）
        self.no_hit_since = 0.0
        self.episode_damage_dealt = 0.0
        self.episode_damage_taken = 0.0

        # 资源跟踪（游戏不给直接字段，用动作历史推断）
        self.orc_points = 4
        self.sub_used_at = -1e9
        self.cd_until = {}

        # ---- 射程表（掩码要用，见 action_mask 的「射程门」）----
        # models/range_cal.json 里既有单次抽样的 max_hit，也有 27 发样本统计出的
        # reliable（skill1=1.8 / skill3=0.9）。range_of() 优先用 reliable。
        self._range_cal = {}
        try:
            import json as _json
            _rp = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                               "models", "range_cal.json")
            with open(_rp, "r", encoding="utf-8") as _f:
                self._range_cal = _json.load(_f) or {}
        except Exception:
            self._range_cal = {}

        # ---- 场地包围盒（坐标归一化用）----
        FN.reload()

    # ------------------------------------------------------------ 连接

    def _ensure_cap(self):
        if self._act is None:
            import nrtnet
            self._act = nrtnet.ActClient()
        if self._cap is None and not self.video and not self.use_mem:
            import nrtnet
            self._cap = nrtnet.CapClient()
            self._cap.read_header()

    def _ensure_video(self):
        if self._vid is not None:
            return
        from nrtvideo import VideoStream
        self._vid = VideoStream(w=self.fw, h=self.fh, fps=self.fps, time_limit=180)
        self._vid.start()

    def _restart_video(self):
        """screenrecord 有 180 秒上限，且 adb 管道会自己断。
        断流时 next_frame() 返回 (None, None)，不重连就会让整局训练炸掉。"""
        try:
            if self._vid is not None:
                self._vid.close()
        except Exception:
            pass
        self._vid = None
        time.sleep(0.4)
        self._ensure_video()

    def _grab(self, tries=3):
        """取一帧。返回 None 表示这一轮彻底取不到（调用方要跳过这步而不是崩）。"""
        if self.use_mem:
            return self._grab_slow()
        if self.video:
            for _ in range(tries):
                self._ensure_video()
                _, fr = self._vid.next_frame()
                if fr is not None:
                    return fr
                self._restart_video()
            return None
        self._ensure_cap()
        _, fr = self._cap.next_frame()
        return fr

    # ---- 内存模式下的慢速截图（只用于读奥义点/光环，每 N 步一次）----
    _ADB = _find_adb()
    _SERIAL = _find_serial()
    _CAPDIR = None

    def _grab_slow(self, tries=3):
        """screencap 全屏 PNG，返回 RGB uint8[w,h,3]。约 200~280ms，别每步都调。"""
        import subprocess
        import tempfile
        from PIL import Image
        d = self.__class__._CAPDIR
        if d is None:
            d = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                             "..", ".cap")
            d = os.path.abspath(d)
            os.makedirs(d, exist_ok=True)
            self.__class__._CAPDIR = d
        path = os.path.join(d, "_env.png")
        for _ in range(tries):
            try:
                with open(path, "wb") as f:
                    subprocess.run([self._ADB, "-s", self._SERIAL,
                                    "exec-out", "screencap", "-p"],
                                   stdout=f, stderr=subprocess.DEVNULL,
                                   timeout=25)
                im = Image.open(path)
                im.load()
                return np.asarray(im.convert("RGB"))
            except Exception:
                time.sleep(0.15)
        return None

    def _send(self, idx):
        self._ensure_cap()
        # ★ 27 槽动作空间（2026-11-07）：22..26 是长按派生（奥义 / 长按平 a），
        #   设备侧 nrtact 还是 22 槽版本（云端没 NDK 编译不了 27 槽），直接发
        #   `act1 22` 会被静默忽略。nrt_hold.press() 用现成的 tap + combo
        #   原语把长按拼出来，所以这里不能再用裸 send。
        import nrt_hold
        return nrt_hold.press(self._act, idx)

    # ------------------------------------------------------------ 观测

    # ------------------------------------------------------------ 内存快照
    def _live_snap(self):
        """一帧内存快照：优先 live_fast（~40 ms），退化才回 live_read（~180 ms）。

        ★ 2026-12-12 22:5x：observe() 实测 143~371 ms，拆开看全是
          live_read.read() 的 182 ms（12 次 adb 往返）+ orb_px 224 ms。
          live_fast 把指针链解析搬进一局一次的 build()，每帧只剩 2 轮批读
          （实测 37~50 ms），且输出结构与 live_read.read() 对齐。
          build 一局只做一次；actor 被销毁（复位/换局）时 frame() 返回
          ok=False（why='pm-gone'），这里重建一次再重试，仍失败才退化。
        """
        import live_read as _LR
        p = _LR.pid()
        if not p:
            return None
        # ★ 2026-12-13 06:0x：`_no_slow_live` 是给「实时采集循环」用的逃生阀。
        #   断链（退出对局/换局）时 live_fast.frame() 会失败，老代码退化到
        #   `_LR.read()`，而它内部 `resolve(budget_s=90)` 会做全量扫描 ——
        #   实测单拍 186 s（`.cap/hteach-hbtest.jsonl` 只有 1 拍、耗时 186.6 s）。
        #   置 True 时失败就返回 None，由调用方（human_teach 的心跳闸门）
        #   负责重建，绝不在这里做重活。
        _noslow = bool(getattr(self, '_no_slow_live', False))
        f = getattr(self, '_fast', None)
        if f is not None and (f.pid != p or not f.T):
            f = None
            self._fast = None
        if f is None:
            # ★ 2026-12-13 06:3x：noslow 下 build 失败要有冷却，否则每一拍都去
            #   build 一次（实测 0.9~1.1 s/拍，_tick2.py tick69~81 连续 13 拍）。
            _try_at = float(getattr(self, "_fast_try", 0.0) or 0.0)
            # ★ 2026-12-13 06:5x：冷却从 6.0 s 降到 1.0 s。6 s 太长 ——
            #   重建刚成功时若一拍摄像失败，之后 6 s 都返回 None，
            #   心跳闸门判定「链路一直断」→ 又触发一次整套重建（hb12 连刷 20 次）。
            if _noslow and (time.time() - _try_at) < 1.0:
                return None
            self._fast_try = time.time()
            import live_fast as _LF
            f = _LF.Fast(pid=p)
            # ★ 2026-12-13 13:3x：实战（PVP）里 cd_live.resolve 必然 scan-miss，
            #   只能靠上一步 wait_battle_fast 从 fighter table 拿到的两侧 pm 建链。
            #   self._pms 由调用方（human_teach / autoplay）在进局后写入。
            _pms = getattr(self, '_pms', None)
            try:
                f.build(verbose=False, pms=_pms)
            except Exception:
                self._fast = None
                return None if _noslow else _LR.read()
            self._fast = f
        try:
            s = f.frame()
        except Exception:
            s = None
        if not (s and s.get('ok')):
            # ★ 2026-12-13 07:0x：带 CD 的那一轮若真失败（连接抖动/坏地址），
            #   再用 with_cd=False 读一次 —— 血量/坐标/动作全在这一份里，
            #   CD 只是锦上添花。实测 hb13 的 obs42 连锁缺列就是「带 CD 失败
            #   → 整帧丢 → env._live 恒 None」，而同一时刻不带 CD 是好的。
            try:
                s2 = f.frame(with_cd=False)
                if s2 and s2.get('ok'):
                    s = s2
            except Exception:
                pass
        if s and s.get('ok'):
            return s
        # ★ 2026-12-13 06:3x：noslow 模式下**绝不在这里重建**。
        #   实测（.tmp/_tick_probe.py，真退局重进）旧写法在这里 build 一次
        #   （fp1 扫 1.7 s + 各侧解析），frame 仍然失败，下一拍又来一次 ——
        #   单拍从 0.2 s 涨到 7~11 s，主循环看上去像卡死。
        #   职责分工：这一层只负责「读」，重建由 human_teach 的心跳闸门调
        #   duel_ready.wait_battle_fast() 统一做（它复用常驻 fp1 扫描器，
        #   且能等到对局真正就绪）。这里丢掉坏实例直接返 None。
        if _noslow:
            # ★ 2026-12-13 06:5x：**保留实例**，下一拍再试。
            #   原来这里 self._fast = None，于是下一拍 _hb_probe 看到 None、
            #   心跳闸门判「链路断」→ 立刻整套重建；而重建只解决「对象换了」，
            #   解决不了「这一拍恰好读失败」。实测 hb11/hb12 因此各连刷 20+ 次。
            #   真正断链（退出对局）时 frame() 会一直返回 frame=0，那条由
            #   _hb_probe 的 why 分支负责判定，不靠这里清实例。
            return None
        # actor 被销毁 / 换了 pid：重建一次
        try:
            f.build(verbose=False)
            s = f.frame()
            if s and s.get('ok'):
                return s
        except Exception:
            self._fast = None
        return _LR.read()

    def observe(self, frame=None):
        """观测一步。

        2026-11-02 改造（阶段 1 打通后）：血量走 /proc/pid/mem（nrtread，~0.5ms），
        不再靠截图画素。截图只用来读奥义点/光环，而且每 `orb_every` 步才做一次，
        这样 step 频率从 0.6 Hz 提到 3+ Hz。
        """
        now = time.time()
        st = {}
        loc = self._last_loc or {}

        # ---- 血量 + CD：内存（快路径），退化时才截图 ----
        # ★ 2026-12-12：换源。nrt_state.read() 实测 766 ms（它会触发「两侧血量
        #   相同就重定位」的分支），而 live_read.read() 一帧把双方 hp/pos/CD/
        #   actionID 全读完只要 6.7 ms（100 倍）。快照同时喂给下面的 CD 位与掩码。
        self._live = None
        if self.use_mem:
            try:
                _s = self._live_snap()
                if _s and _s.get('ok'):
                    self._live = _s
                    _rs = _s['self'].get('hp_ratio')
                    _ro = _s['opp'].get('hp_ratio')
                    if _rs is not None:
                        st["hp_self"] = _rs
                    if _ro is not None:
                        st["hp_opp"] = _ro
                    # 把真值 CD 灌进 btn_cd / item_cd（旧来源 nrt_state 从不填这两项，
                    # 导致 v[8..14] 长期是常量 1.0）
                    _bc, _ic = {}, {}
                    for _sl, _nm in (('attack', 'attack'), ('skill1', 'skill1'),
                                     ('skill2', 'skill2'), ('skill3', 'skill3'),
                                     ('sub', 'substitute'), ('ult', 'ult')):
                        _v = (_s['self'].get('cd') or {}).get(_sl)
                        if _v is not None:
                            _bc[_nm] = 0.0 if _v.get('ready') else 1.0
                    for _sl in ('summon', 'scroll'):
                        _v = (_s['self'].get('cd') or {}).get(_sl)
                        if _v is not None:
                            _ic[_sl] = 0.0 if _v.get('ready') else 1.0
                    if _bc:
                        st["btn_cd"] = _bc
                    if _ic:
                        st["item_cd"] = _ic
            except Exception:
                self._live = None
        if not st and not getattr(self, "_no_slow_live", False):
            # ★ 2026-12-13 06:4x：noslow（实时采集）下不要退这一步。
            #   实测断链期间它每拍 0.25~1.0 s（_tick3.log：ob=250~1000），
            #   而返回值仍是死缓存里的垃圾血（models/hp_side.json pid=20094）。
            #   断链就老实留空，由心跳闸门重建。
            try:
                import nrt_state
                mr = nrt_state.read(validate=False, with_orbs=False)
                if mr:
                    st["hp_self"] = mr["self"]["ratio"]
                    st["hp_opp"] = mr["opp"]["ratio"]
            except Exception:
                st = {}
        if not st and getattr(self, "_no_slow_live", False):
            # ★ 2026-12-13 06:4x：noslow 下没有内存快照就是断链，别去 screencap
            #   （_grab_slow 200~280 ms + OpenCV state() 解析，实测断链期 ob=1.4~1.9 s）。
            #   直接给 NaN 观测（不返回 _last_obs：那会造出重复帧，
            #   建集侧 dup 比例虚高且看不出断链）。obs_contract.check() 会丢掉这一帧。
            self.steps += 1
            return np.full(STATE_DIM, np.nan, dtype=np.float32), {}, dict(self._last_loc or {})
        if not st:
            frame = frame if frame is not None else self._grab()
            if frame is None:
                if getattr(self, "_last_obs", None) is not None:
                    return self._last_obs
                # ★ 2026-11-04：这里原来 raise RuntimeError，把整次长跑在最后一局打死
                # （main3 采集就是死在 11740 步）。改成返回全 NaN 观测——位置类本来就
                # 用 NaN 表示失效，obs_contract.check() 会把这一帧丢掉，采集循环能继续。
                nan_v = np.full(STATE_DIM, np.nan, dtype=np.float32)
                return nan_v, {}, dict(self._last_loc or {})
            st = self.ext.state(frame)
            loc = nrt_ring.locate(frame) if self.use_ring else {}

        # ---- 光环：非内存路径才降频截图（use_mem 时奥义点走 orb_source，见下方）----
        need_orb = (self.steps % self.orb_every == 0)
        if need_orb and not self.use_mem:
            frame2 = frame
            if frame2 is not None:
                try:
                    self._sync_ext(frame2)
                    self._last_orbs = {
                        "self": self.ext.chakra_self(frame2),
                        "opp": self.ext.chakra_opp(frame2),
                    }
                    if self.use_ring:
                        loc = nrt_ring.locate(frame2) or loc
                        self._last_loc = loc
                except Exception:
                    pass

        # ---- 位置：内存直读（pos_live，0.5 ms）----
        # 2026-11-04 换源：**pos_mem 已死**（它按「Transform=四元数(4)+位置(3)、
        #   位置在 +0x10」读，实测位置在记录 +8、stride 0x18，且 pos_field.json
        #   里没有 self_t/opp_t 字段 → load() 恒 fallback 到 pid 21083 的常量，
        #   读出来 self=[1,0,0] / opp=[nan,nan,nan] / dist=nan）。
        #   NaN 会被 _clip01 静默变成 1.0（max(0,min(1,nan))=1.0），
        #   于是 v[19] 恒 1.0、v[5] 恒 0 —— 假观测且不报错。
        # 现在统一走 pos_live.read()，并且 NaN 直接判失效（见下面的 _fin）。
        self._pos_ok = False
        self._pos_err = None
        if self.use_mem:
            try:
                # ★ 2026-12-12：优先用 live_read 快照里的坐标（同一把批读，0 额外成本）。
                #   pos_live 依赖 models/transform.json 缓存，pid 一变就整块失效。
                if self._live is not None:
                    pr = {"self": self._live['self'].get('pos'),
                          "opp": self._live['opp'].get('pos')}
                    if pr["self"] is None or pr["opp"] is None:
                        raise RuntimeError("live pos None")
                elif getattr(self, "_no_slow_live", False):
                    # ★ 2026-12-13 06:4x：noslow 下 _live 为空 = 链路已断。
                    #   绝不能退 pos_live.read()：它会走 _read_fb(allow_build=True)
                    #   → fast_build.build()（fp1 全扫 1.7 s），而心跳闸门每拍都在
                    #   等重建 → 实测断链期 1.4~2.2 s/拍（_tick4.log tick109~119）。
                    raise RuntimeError("noslow: live 快照缺失，跳过坐标读")
                else:
                    import pos_live as _PL
                    pr = _PL.read()
                s_xyz = tuple(pr["self"])
                o_xyz = tuple(pr["opp"])
                # NaN / 哨兵（nrtread 对未映射地址返回 -12345.0）一律判失效
                if any((v != v) or abs(v) > 1e4 for v in (s_xyz + o_xyz)):
                    self._pos_err = "坐标含 NaN/哨兵: self=%r opp=%r" % (s_xyz, o_xyz)
                else:
                    du, dv = FN.norm_uv(s_xyz)
                    ou, ov = FN.norm_uv(o_xyz)
                    rs, rc = FN.rel_dir(s_xyz, o_xyz)
                    self._last_loc = {
                        "dist": float(FN.ground_dist(s_xyz, o_xyz)),
                        "self_pos": [du, dv],          # 场地包围盒归一化，不是 /8+0.5
                        "opp_pos": [ou, ov],
                        "self_xyz": s_xyz, "opp_xyz": o_xyz,
                        "rel_sin": rs, "rel_cos": rc,
                        "facing": rc > 0.0,            # 兼容旧字段：对手是否在我前方
                        "src": "mem:pos_live",
                    }
                    loc = self._last_loc
                    self._pos_ok = True
            except Exception as e:
                self._pos_err = repr(e)
                self._pos_ok = False
        if not self._pos_ok and not loc:
            loc = getattr(self, "_last_loc", {}) or {}

        # nan 感知：读不到血量就是「这一帧不可用」，不是「满血」
        _hs, _ho = _num(st.get("hp_self")), _num(st.get("hp_opp"))
        hp_s = float("nan") if _hs is None else _hs
        hp_o = float("nan") if _ho is None else _ho

        # ---- 奥义点：内存直读（live_fast 的 pm+0x60 / pm+0x68 TSS 槽）----
        # ★ 2026-12-12 定位：奥义点在 PlayerModel+0x60（当前）/ +0x68（上限），
        #   是 KHTssSdtIntSlot，解码后直接 == 奥义点数（不是旧的 orbs+5 编码）。
        #   逐帧对照像素 8/8 一致；作为唯一主路径，像素/线程计数器只做兜底。
        #   实测（练习场）：单点复位→双方满 4；长按二技能放奥义→self 4→0。
        orb_mem_ok = False
        _lv = (self._live or {}).get("self") or {}
        _lo = (self._live or {}).get("opp") or {}
        if _lv.get("orbs") is not None:
            self._last_orbs = {"self": int(_lv["orbs"]),
                               "opp": int(_lo.get("orbs") if _lo.get("orbs") is not None
                                          else self._last_orbs.get("opp", 4))}
            st["orb_max_self"] = _lv.get("orbs_max")
            st["orb_max_opp"] = _lo.get("orbs_max")
            orb_mem_ok = True
        # ---- 兜底 1：orb_mem（旧 orbs+5 编码，本版本一般读不到）----
        if not orb_mem_ok:
            try:
                import orb_mem as _OM
                n = _OM.get()
                if n is not None:
                    self._last_orbs = {"self": int(n),
                                       "opp": self._last_orbs.get("opp", 4)}
                    orb_mem_ok = True
            except Exception:
                pass
        # ---- 兜底 2：像素（band 截图 200~320 ms，按时间节流）----
        if not orb_mem_ok:
            _t_px = getattr(self, "_orb_px_t", -1e9)
            if (time.time() - _t_px) >= ORB_PX_INTERVAL:
                self._orb_px_t = time.time()
                try:
                    import orb_px as _OPX
                    _r = _OPX.read()
                    if _r.get("ok"):
                        self._last_orbs = {"self": int(_r["self"]),
                                           "opp": int(_r["opp"])}
                        self._orb_px_cache = self._last_orbs
                        orb_mem_ok = True
                except Exception:
                    pass
        # ---- 兜底 3：纯事件计数器 ----
        if not orb_mem_ok:
            try:
                import orb_tracker as _OT
                self._orb_trk = self._orb_trk or _OT.get_global()
                self._last_orbs = {"self": int(self._orb_trk),
                                   "opp": self._last_orbs.get("opp", 4)}
            except Exception:
                pass

        st["chakra_self"] = self._last_orbs.get("self", 4)
        st["chakra_opp"] = self._last_orbs.get("opp", 4)
        ch_s = float(st["chakra_self"])
        ch_o = int(st["chakra_opp"])
        items = st.get("item_cd") or {}
        cds = st.get("btn_cd") or {}

        # 掉血 -> 更新命中时刻 / 奥义点
        # 注意：`orc_points` 现在是 API 兼容字段，真值来自画面读数（橙色小点）。
        # 保留递增逻辑只用于两个读数不同步时的兜底。
        if self.prev_hp_opp is not None:
            dmg = self.prev_hp_opp - hp_o
            if dmg > 1e-4:
                self.episode_damage_dealt += dmg
                self.last_hit_t = now
                self.orc_points = max(self.orc_points, int(round(ch_s)))
                # 命中对手 → 奥义点 +1（用户 m11629）
                if self._orb_trk is not None:
                    self._orb_trk.on_hit()
                    self._orb_trk.maybe_verify()
        if self.prev_hp_self is not None:
            dmg = self.prev_hp_self - hp_s
            if dmg > 1e-4:
                self.episode_damage_taken += dmg
                self.last_hurt_t = now      # 受击：替身窗口由此计时
                self._hp_dirty = True       # 受击 → 可能用替身，重读

        # 奥义点以画面读数为准（用户 m09628/m09941：查克拉=奥义点，读数在替身下方）
        _ch = _num(ch_s)
        self.orc_points = int(round(_ch)) if _ch is not None else 0

        self.prev_hp_self, self.prev_hp_opp = hp_s, hp_o

        dist = loc.get("dist")
        # **不要**把缺失的 dist 当成 1.0：_clip01(nan) 在 Python 里返回 1.0
        # （max(0.0, min(1.0, nan)) == 1.0，不抛异常），NaN 会静默变成
        # 「距离最远」的合法值，模型学到的是假关系。这里改成显式失效标记。
        if dist is None or (dist != dist):
            dist = None
        sp = loc.get("self_pos") or [0.5, 0.5]
        op = loc.get("opp_pos") or [0.5, 0.5]
        rel_sin = loc.get("rel_sin")
        rel_cos = loc.get("rel_cos")

        # 替身 CD
        # ★ 2026-11-12：fallback 从 5.0 改成 `A.sub_cd_of()`（当前 15.0）。
        #   5.0 是 2026-11-01「未实测沿用保守值」留下的，实测后果是
        #   `obs34[7]`（I_SUB_CD）在 2376 拍里**恒为 0.0** —— 整维常量、白给。
        _sub_cd_full = A.sub_cd_of() if hasattr(A, "sub_cd_of") else A.CD.get(A.SUB, 15.0)
        _sub_live = ((self._live or {}).get('self', {}).get('cd') or {}).get('sub')
        if _sub_live is not None and _sub_live.get('total'):
            # ★ 2026-12-12：替身 CD 有真值就用真值（SkillModel TSS 槽），
            #   不再靠 sub_used_at 自己数秒；「能否放」还要看受击窗口，掩码里单独判。
            sub_cd = _clip01(float(_sub_live.get('left') or 0) / max(1.0, float(_sub_live['total'])))
            sub_ready = 1.0 if _sub_live.get('ready') else 0.0
        else:
            sub_remain = _sub_cd_full - (now - self.sub_used_at)
            sub_cd = _clip01(sub_remain / max(1e-6, _sub_cd_full))
            sub_ready = 1.0 if sub_cd <= 0.0 else 0.0

        no_hit = 0.0 if self.last_hit_t is None else (now - self.last_hit_t)
        self.no_hit_since = no_hit

        v = np.zeros(STATE_DIM, dtype=np.float32)
        v[0] = _clip01(hp_s)
        v[1] = _clip01(hp_o)
        v[2] = float(np.clip(hp_s - hp_o, -1, 1))
        v[3] = _clip01(ch_s / 4.0)          # 我方奥义点（0..4 → 0..1）
        v[4] = _clip01(ch_o / 4.0)          # 对手奥义点
        # 位置相关四维在失效时必须显式写 nan（而不是伪装成合法值）。
        # 训练侧读到时直接丢弃该步，绝不把 NaN 当成 1.0 学进去。
        if rel_cos is not None and rel_cos != rel_cos:
            rel_cos = None
        if rel_sin is not None and rel_sin != rel_sin:
            rel_sin = None
        if dist is None or rel_cos is None or rel_sin is None:
            # 位置块要么全有效要么全 nan：半帧有效会让模型把「旧坐标 + 新朝向」当真
            v[5] = np.nan
            v[15] = v[16] = v[17] = v[18] = np.nan
            v[19] = np.nan
            v[20] = np.nan
            v[21] = np.nan
        else:
            v[5] = 1.0 if dist < HIT_RANGE else 0.0   # 进没进命中窗口
            v[15] = _clip01(sp[0])
            v[16] = _clip01(sp[1])
            v[17] = _clip01(op[0])
            v[18] = _clip01(op[1])
            v[19] = _clip01(dist / DIST_NORM)         # 按场地尺寸归一化，不是裸 clip
            # 朝向：用方位角连续量替掉「对手在右=1」布尔。
            # 前向=x 正方向，(sin,cos) 各占一维，模型能区分正前/侧前/正后。
            v[20] = float(rel_cos)
            v[21] = float(rel_sin)
        v[6] = sub_ready
        v[7] = sub_cd
        # ★ 2026-12-12：cds/items 现在是真值布尔（False=就绪 / True=冷却中），
        #   见上面 live_read 灌入处。取不到时按「就绪」处理（1.0），不再默认冷却。
        v[8] = 1.0 - float(cds.get("attack", 0) or 0)
        v[9] = 1.0 - float(cds.get("skill1", 0) or 0)
        v[10] = 1.0 - float(cds.get("skill2", 0) or 0)
        v[11] = 1.0 - float(cds.get("skill3", 0) or 0)
        v[12] = 1.0 - float(cds.get("substitute", 0) or 0)
        v[13] = 1.0 - float(items.get("summon", 0) or 0)
        v[14] = 1.0 - float(items.get("scroll", 0) or 0)
        if self._live is not None:
            # 对手 CD 也进 st（供 obs34 / 决策层用，不改 24 维布局）
            _ocd = self._live['opp'].get('cd') or {}
            st["opp_cd"] = {k: {'left': x.get('left'), 'total': x.get('total'),
                                'ready': x.get('ready')} for k, x in _ocd.items()}
            st["self_cd"] = {k: {'left': x.get('left'), 'total': x.get('total'),
                                 'ready': x.get('ready')}
                             for k, x in ((self._live['self'].get('cd') or {}).items())}
        v[22] = 0.0   # opp_protect（暂无内存来源，保持 0 并在 STATE_KEYS 里标注）
        v[23] = _clip01(no_hit / 10.0)
        return v, st, loc

    # ------------------------------------------------------------ 掩码

    def action_mask(self, st, loc, now=None):
        """按资源与冷却给出合法动作掩码。

        2026-11-02 语义修正（用户 m09615 / m09628）：
          - 「查克拉」= 奥义点（0..4），**不是**二技能的消耗资源
          - 二技能不耗奥义点，只吃原「能量条」（该字段尚未定位，暂不设门槛）
          - 替身消耗 1 奥义点，且只能受击时释放
          - 奥义(skill3)清空全部奥义点 —— 0 点时禁放
        以前 `ch` 取的是 chakra_self（现已是奥义点），拿它去卡二技能是错的。
        """
        now = now or time.time()
        m = np.ones(A.NUM_ACTIONS, dtype=np.float32)
        orbs = int(self.orc_points)
        items = st.get("item_cd") or {}
        cds = st.get("btn_cd") or {}
        dist = (loc or {}).get("dist")

        # UI 冷却中
        name_of = {A.ATTACK: "attack", A.SKILL1: "skill1", A.SKILL2: "skill2",
                   A.SKILL3: "skill3", A.SUB: "substitute"}
        for idx, nm in name_of.items():
            if float(cds.get(nm, 0) or 0) >= 1:
                m[idx] = 0.0

        # 替身：需要奥义点，且只在受击帧附近可用（这里用「最近 1.2s 内受过击」近似）
        if orbs <= 0 or (now - getattr(self, "last_hurt_t", 0.0)) > 1.2:
            m[A.SUB] = 0.0

        # 奥义：没有奥义点放不出来
        if orbs <= 0:
            m[A.SKILL3] = 0.0
        for i in range(A.FIRST_COMBO, A.NUM_ACTIONS):
            if A.COMBO_DEPENDS.get(i) == A.SKILL3 and orbs <= 0:
                m[i] = 0.0

        # 通灵/密卷按 UI 状态
        if float(items.get("summon", 0) or 0) >= 1:
            m[A.SUMMON] = 0.0
        if float(items.get("scroll", 0) or 0) >= 1:
            m[A.SCROLL] = 0.0

        # 连招依赖起手技可用（不再传 chakra，那参数已无意义）
        for i in range(A.FIRST_COMBO, A.NUM_ACTIONS):
            ok, _why = A.cd_of(i, cd_until=self.cd_until, now=now)
            if not ok:
                m[i] = 0.0

        # ---- 射程门（2026-11-04 新增）----
        # 旧版完全没用 dist 做掩码：只要 CD 好就允许放技能，模型学到的是
        # 「距离 3 身位也要放大招」这种必然落空的策略，训练信号全是噪声。
        # 现在按 models/range_cal.json 的**统计射程**（reliable，27 发样本定案）
        # 决定该技能此刻是否可能命中。距离未知时：不禁移动，但禁所有攻击动作
        #   —— 宁可让策略学会「先走近」，也不要它闭着眼乱放。
        if dist is None:
            for i in list(range(A.ATTACK, A.NUM_ACTIONS)) + list(range(A.FIRST_COMBO, A.NUM_ACTIONS)):
                if 0 <= i < len(m):
                    m[i] = 0.0
        else:
            for idx, nm in ACTION_RANGE_KEY.items():
                if idx >= len(m):
                    continue
                r = self.range_of(nm)
                if r is not None and dist > r:
                    m[idx] = 0.0

        # 全被禁 -> 至少允许移动
        if m.sum() <= 0:
            m[:9] = 1.0
        return m

    def range_of(self, name):
        """该动作的统计射程（超出必空）。None 表示无数据，不做限制。

        数据源 models/range_cal.json，实际结构是嵌套的：
            {"skills": {"skill1": {"max_hit": 2.468,
                                   "_stat": {"reliable": 1.8, "edge": 2.4, "curve": [...]}}}}
        优先用 `_stat.reliable`（27 发样本统计，rate>=0.8 的最远距离）：
          skill1 = 1.8  （15/15 全中，d=1.86 仍中、2.38 全空）
          skill3 = 0.9  （9/9 全中，d=0.88 中、1.30 空）
        没有 _stat 的槽位退回 `max_hit`（单次抽样，只当宽松上界）。
        """
        rc = self._range_cal or {}
        ent = (rc.get("skills") or {}).get(name)
        if not ent:
            ent = rc.get(name)
        if not isinstance(ent, dict):
            return None
        st = ent.get("_stat") or {}
        v = st.get("reliable")
        if v is None:
            v = ent.get("max_hit")
        try:
            v = float(v)
        except Exception:
            return None
        if v != v or v <= 0:
            return None
        return v

    # ------------------------------------------------------------ 奖励

    def compute_reward(self, prev_st, st, action, now):
        r = R_IDLE
        hp_s0 = _num(prev_st.get("hp_self"))
        hp_o0 = _num(prev_st.get("hp_opp"))
        hp_s1 = _num(st.get("hp_self"))
        hp_o1 = _num(st.get("hp_opp"))
        # 任一端血量读到 nan：这一步的伤害账无意义。返回 0 而不是 nan ——
        # nan 会经 advantage 进入 backward，一次就把全部权重变成 nan（实测 10/10 张量）。
        if None in (hp_s0, hp_o0, hp_s1, hp_o1):
            return 0.0, 0.0, 0.0

        dmg_dealt = max(0.0, hp_o0 - hp_o1)
        dmg_taken = max(0.0, hp_s0 - hp_s1)
        # 0.0004 级别的抖动是内存量化噪声（≈1242 点血），不是命中
        hit = dmg_dealt > HIT_EPS
        hurt = dmg_taken > HIT_EPS
        if hit:
            r += R_DAMAGE_DEALT * dmg_dealt * 10.0
            if A.is_combo(action) or action in (A.SKILL1, A.SKILL2, A.SKILL3):
                r += R_CHAKRA_HIT
        if hurt:
            r += R_DAMAGE_TAKEN * dmg_taken * 10.0
            # 被打时如果用替身躲掉（同一时刻按了替身）
            if action == A.SUB:
                r += R_SUB_GOOD
            else:
                r += R_SUB_WASTE * 0.0

        # 空替惩罚
        if action == A.SUB and not hurt and not hit:
            r += R_SUB_WASTE

        # 奥义点空放奥义（skill3）= 浪费全部奥义点
        orbs = float(st.get("chakra_self") or 0.0)   # 0..4 整数（奥义点）
        if action in (A.SKILL3,) and not hit and orbs >= 4:
            r += R_CHAKRA_WASTE

        # 节奏惩罚：长时间不交战。硬封顶到 R_IDLE_CAP（-0.2/步），
        # 否则 4 秒后按 (no_hit-4)/2 线性增长最多到 -0.6/步，累计可压过胜负奖励。
        if self.no_hit_since > 4.0:
            pen = R_IDLE_LONG * min(3.0, (self.no_hit_since - 4.0) / 2.0)
            r += max(R_IDLE_CAP, pen)

        # 终局
        if hp_o1 <= 0.001 < hp_o0:
            r += R_WIN
        if hp_s1 <= 0.001 < hp_s0:
            r += R_LOSE

        return r, dmg_dealt, dmg_taken

    # ------------------------------------------------------------ step

    def reset(self, seed=None, options=None):
        super().reset(seed=seed) if HAVE_GYM else None
        self.steps = 0
        self.prev_hp_self = None
        self.prev_hp_opp = None
        self.last_hit_t = time.time()
        self.last_hurt_t = -1e9
        self.no_hit_since = 0.0
        self.episode_damage_dealt = 0.0
        self.episode_damage_taken = 0.0
        self.orc_points = 4
        # reset 的语义 = 一局重开（调用方负责已经点了 HUD 复位/长按复位），
        # 所以奥义点回到满（用户 m11629：复位会使奥义点回满）。
        if self._orb_trk is not None:
            self._orb_trk.on_reset()
        self.sub_used_at = -1e9
        self.cd_until = {}
        v, st, loc = self.observe()
        self._last_st = st
        info = {"st": st, "loc": loc, "obs_ok": bool(np.all(np.isfinite(v))),
                "damage_dealt": 0.0, "damage_taken": 0.0}
        return v, info

    def step(self, action):
        action = int(action)
        now = time.time()
        # 内存模式下不需要逐步截图（截图 200ms 会把 step 压到 0.6Hz）。
        # `prev_st` 用上一次 observe 的结果即可 —— reward 只需要血量差。
        if self.use_mem and getattr(self, "_last_st", None) is not None:
            prev_st = self._last_st
        else:
            prev_frame = self._grab()
            prev_st = self.ext.state(prev_frame)

        # 冷却记录
        if action == A.SUB:
            self.sub_used_at = now
            self.orc_points = max(0, self.orc_points - 1)
            # 替身消耗 1 点（用户 m11629）。是否真生效由「受击窗口」判据近似：
            # 只有在最近 1.2s 内受过击时才可能触发，action_mask 已保证这一点。
            if self._orb_trk is not None:
                self._orb_trk.on_sub()
        cd = A.CD.get(action)
        if cd is not None:
            self.cd_until[action] = now + cd
        elif A.is_combo(action):
            self.cd_until[action] = now + 4.5

        self._send(action)
        self.steps += 1
        # ── 定节拍 + 延迟归属 ──────────────────────────────────────────
        # 实测「下发 → 真正扣血」恒为 500 ms（8/8 一致，见 nrt_rollout 注释）。
        # 串行 sleep(0.25) 既等不够（漏掉一半伤害）又把帧率压到 3.3 Hz。
        # 这里改成固定节拍 1/hz 发动作，把观测到的掉血归属到 lag_steps 步之前，
        # 与真实玩家的时序一致，也是 FootsiesGym/AlphaStar 的做法。
        if self.use_mem:
            if self._nxt is None:
                self._nxt = now
            self._nxt += self.period
            slack = self._nxt - time.time()
            if slack > 0:
                time.sleep(slack)
            frame = None
        else:
            frame = self._grab()
        v, st, loc = self.observe(frame)
        self._last_st = st

        # 延迟归属：本拍观测到的掉血属于 lag_steps 步之前发出的动作
        attr = action
        if self.use_mem and len(self._hist) >= self.lag_steps:
            attr = self._hist[-self.lag_steps][1]
        self._hist.append((time.time(), action, st.get("hp_self"), st.get("hp_opp")))
        if len(self._hist) > 32:
            self._hist = self._hist[-32:]

        reward, dd, dt = self.compute_reward(prev_st, st, attr, now)

        terminated = bool(st.get("hp_self", 1) <= 0.001 or st.get("hp_opp", 1) <= 0.001)
        truncated = self.steps >= self.max_steps

        info = {
            "st": st, "loc": loc,
            # 观测是否可用于训练（坐标源失效 → False，训练侧直接丢弃该步）
            "obs_ok": bool(np.all(np.isfinite(v))),
            "damage_dealt": dd, "damage_taken": dt,
            "no_hit": self.no_hit_since,
            "orc": self.orc_points,
        }
        return v, float(reward), terminated, truncated, info

    def close(self):
        if self._vid is not None:
            try:
                self._vid.close()
            except Exception:
                pass
            self._vid = None
        if self._cap is not None:
            try:
                self._cap.close()
            except Exception:
                pass
            self._cap = None


# ---------------------------------------------------------------- CLI

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--random-bench", type=int, default=0)
    ap.add_argument("--fps", type=int, default=15)
    ap.add_argument("--video-size", default="1280x720")
    ap.add_argument("--no-video", action="store_true")
    ap.add_argument("--steps", type=int, default=60)
    args = ap.parse_args()

    w, h = (int(x) for x in args.video_size.lower().split("x"))
    env = NrtEnv(frame_w=w, frame_h=h, fps=args.fps, video=not args.no_video)

    if args.check:
        v, st, loc = env.observe()
        print("state dim", v.shape, "dtype", v.dtype)
        for k, val in zip(STATE_KEYS, v):
            print("  %-14s %+.3f" % (k, val))
        print("raw st", {k: st.get(k) for k in
                         ("hp_self", "hp_opp", "chakra_self", "chakra_opp", "item_cd", "btn_cd")})
        print("loc", loc)
        m = env.action_mask(st, loc)
        print("mask allowed:", np.nonzero(m)[0].tolist())
        env.close()
        return

    if args.random_bench:
        rng = np.random.default_rng(0)
        v, info = env.reset()
        total = 0.0
        hits = 0
        acted = {}
        t0 = time.time()
        for i in range(args.random_bench):
            st = info["st"]
            loc = info["loc"]
            m = env.action_mask(st, loc)
            p = m / m.sum()
            a = int(rng.choice(len(m), p=p))
            acted[A.name_of(a)] = acted.get(A.name_of(a), 0) + 1
            v, r, term, trunc, info = env.step(a)
            total += r
            if info["damage_dealt"] > 0:
                hits += 1
            if i % 25 == 0:
                print("step %3d r=%+7.3f hp %.3f/%.3f orc=%d nohit=%.1fs" %
                      (i, r, st.get("hp_self", 0), st.get("hp_opp", 0),
                       info["orc"], info["no_hit"]))
            if term or trunc:
                break
        dt = time.time() - t0
        print("=== random bench ===")
        print("steps", args.random_bench, "time %.1fs" % dt,
              "fps %.1f" % (args.random_bench / max(1e-6, dt)))
        print("total reward %.2f" % total)
        print("hit steps", hits)
        print("actions", acted)
        env.close()
        return

    ap.print_help()


if __name__ == "__main__":
    main()
