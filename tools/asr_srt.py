"""用 faster-whisper 给视频生成 SRT 字幕（本机 CPU，24 核）。

背景：BV1W7Hh6mEJh 这类教学视频**没有字幕轨**，讲解全在人声里。
不转写就只能靠画面猜，而 `video_storyboard(transcriptFile=...)` 可以直接吃 SRT，
一旦有了字幕，后面每一段的阅读成本从「看图猜」变成「读文字」。

用法：
  py -u tools/asr_srt.py --video <mp4> --out <srt> [--model small] [--lang zh]
  py -u tools/asr_srt.py --video <mp4> --json <json>      # 同时出带时间戳的 json

注意：
  * 第一次跑会联网下载模型（small ~ 500 MB），之后走缓存。
  * CPU int8 在 24 核上约为 3~6 倍实时（2 小时片子约 25~40 分钟）。
  * `vad_filter=True` 很关键：教学视频里有大量只有游戏音效的时段，
    不切掉会hallucinate 出重复句子。
"""
import argparse
import json
import os
import subprocess
import sys
import time

# ★ huggingface.co 在本机不可达（连接超时），必须走镜像，否则模型下不下来。
#   放在 import faster_whisper / huggingface_hub 之前，因为 hub 在导入时读这个变量。
os.environ.setdefault("HF_ENDPOINT", "https://hf-mirror.com")
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

FFMPEG = os.path.join(os.environ.get("USERPROFILE", ""), ".dsh", "tools", "ffmpeg.exe")


def extract_wav(video, wav, sr=16000):
    """抽 16k 单声道 wav —— whisper 只吃这个采样率，直接给 mp4 也行但慢。"""
    exe = FFMPEG if os.path.exists(FFMPEG) else "ffmpeg"
    cmd = [exe, "-y", "-i", video, "-vn", "-ac", "1", "-ar", str(sr),
           "-c:a", "pcm_s16le", wav]
    t0 = time.time()
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0:
        raise SystemExit("ffmpeg 失败:\n" + r.stderr.decode(errors="replace")[-2000:])
    print("[asr] wav 抽取完成 %.1fs -> %s (%.1f MB)"
          % (time.time() - t0, wav, os.path.getsize(wav) / 1048576.0))


def fmt_ts(t):
    h = int(t // 3600)
    m = int((t % 3600) // 60)
    s = t % 60
    # SRT 要求 00:00:01,500（逗号不是小数点；%06.3f 已经带 3 位小数）
    return ("%02d:%02d:%06.3f" % (h, m, s)).replace(".", ",")


def to_srt(segs):
    out = []
    for i, s in enumerate(segs, 1):
        out.append("%d" % i)
        out.append("%s --> %s" % (fmt_ts(s["start"]), fmt_ts(s["end"])))
        out.append(s["text"].strip())
        out.append("")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", default="")
    ap.add_argument("--json", default="")
    ap.add_argument("--model", default="small")
    ap.add_argument("--lang", default="zh")
    ap.add_argument("--beam", type=int, default=5)
    ap.add_argument("--threads", type=int, default=16)
    ap.add_argument("--wav", default="")
    a = ap.parse_args()

    wav = a.wav or os.path.splitext(a.video)[0] + ".16k.wav"
    if not os.path.exists(wav):
        extract_wav(a.video, wav)
    else:
        print("[asr] 复用已有 wav:", wav)

    from faster_whisper import WhisperModel
    t0 = time.time()
    print("[asr] 加载模型 %s (cpu/int8, threads=%d) ..." % (a.model, a.threads))
    model = WhisperModel(a.model, device="cpu", compute_type="int8",
                         cpu_threads=a.threads)
    print("[asr] 模型就绪 %.1fs，开始转写 ..." % (time.time() - t0))

    t1 = time.time()
    segs_it, info = model.transcribe(
        wav,
        language=a.lang,
        beam_size=a.beam,
        vad_filter=True,
        vad_parameters=dict(min_silence_duration_ms=500),
        condition_on_previous_text=False,   # 关掉：长视频里它会自我复读
    )
    print("[asr] 检测语言=%s 概率=%.2f 时长=%.1fs"
          % (info.language, info.language_probability, info.duration))

    segs = []
    last = 0.0
    for s in segs_it:
        segs.append({"start": round(s.start, 3), "end": round(s.end, 3),
                     "text": s.text.strip()})
        if s.end - last > 30:
            last = s.end
            print("  %7.1fs / %.1fs  (%.1f%%, 已 %.1f 分钟)"
                  % (s.end, info.duration, 100.0 * s.end / max(1e-9, info.duration),
                     (time.time() - t1) / 60.0))

    print("[asr] 转写完成 %d 条 / %.1f 分钟" % (len(segs), (time.time() - t1) / 60.0))

    srt = a.out or os.path.splitext(a.video)[0] + ".srt"
    with open(srt, "w", encoding="utf-8") as f:
        f.write(to_srt(segs))
    print("[asr] ->", srt, os.path.getsize(srt), "B")

    if a.json:
        with open(a.json, "w", encoding="utf-8") as f:
            json.dump(segs, f, ensure_ascii=False, indent=1)
        print("[asr] ->", a.json)


if __name__ == "__main__":
    main()
