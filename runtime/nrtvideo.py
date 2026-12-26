"""screenrecord + ffmpeg 视频流采集通道

比 nrtcap（screencap 每帧 fork 一次，~250ms/帧 → 3fps）快一个量级：
设备侧 screenrecord 直接输出 h264 到 stdout，PC 侧 ffmpeg 解码成 rgb24。

实测 640x360 / 4Mbps / fps=12 → 71.9 fps（12s 出 877 帧）。
瓶颈从「每帧一次全屏截图」变成「编码吞吐」，不再随帧数线性变慢。

用法：
    from nrtvideo import VideoStream
    vs = VideoStream(w=640, h=360, fps=15).start()
    ts, fr = vs.next_frame()   # fr 是 uint8[h,w,3]
    vs.close()
"""
import os
import shutil
import subprocess
import time

import numpy as np

ADB = os.environ.get("NRT_ADB", r"D:/MuMu Player 12/shell/adb.exe")
SERIAL = os.environ.get("NRT_SERIAL", "127.0.0.1:16416")
FFMPEG = os.environ.get("NRT_FFMPEG") or shutil.which("ffmpeg") or os.path.join(os.path.expanduser("~"), ".dsh", "tools", "ffmpeg.exe")


class VideoStream:
    def __init__(self, w=640, h=360, fps=15, bitrate=4000000, time_limit=180):
        self.w = w
        self.h = h
        self.fps = fps
        self.bitrate = bitrate
        self.time_limit = time_limit
        self.fsz = w * h * 3
        self.sr = None
        self.ff = None
        self.t0 = 0.0

    def _env(self):
        e = dict(os.environ)
        e["MSYS_NO_PATHCONV"] = "1"
        e["MSYS2_ARG_CONV_EXCL"] = "*"
        return e

    def start(self):
        env = self._env()
        cmd = (f"screenrecord --output-format=h264 --time-limit {self.time_limit} "
               f"--size {self.w}x{self.h} --bit-rate {self.bitrate} -")
        self.sr = subprocess.Popen(
            [ADB, "-s", SERIAL, "exec-out", cmd],
            stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
        self.ff = subprocess.Popen(
            [FFMPEG, "-loglevel", "error",
             "-probesize", "32", "-analyzeduration", "0",
             "-f", "h264", "-i", "-",
             "-vf", f"fps={self.fps}",
             "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
            stdin=self.sr.stdout, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL)
        self.t0 = time.time()
        return self

    def next_frame(self):
        """返回 (ts_us, uint8[h,w,3])；流结束返回 (None, None)"""
        b = self.ff.stdout.read(self.fsz)
        if not b or len(b) < self.fsz:
            return None, None
        fr = np.frombuffer(b, dtype=np.uint8).reshape(self.h, self.w, 3)
        return int((time.time() - self.t0) * 1e6), fr

    def close(self):
        for p in (self.ff, self.sr):
            if p is not None:
                try:
                    p.kill()
                except Exception:
                    pass
        self.ff = self.sr = None


if __name__ == "__main__":
    import sys
    secs = float(sys.argv[1]) if len(sys.argv) > 1 else 5.0
    vs = VideoStream(fps=15, time_limit=int(secs) + 2).start()
    n = 0
    t0 = time.time()
    last = time.time()
    while time.time() - t0 < secs:
        ts, fr = vs.next_frame()
        if fr is None:
            print("stream ended")
            break
        n += 1
        last = time.time()
    el = time.time() - t0
    vs.close()
    print(f"frames={n} elapsed={el:.2f}s fps={n/el:.2f} last={last-t0:.2f}")
