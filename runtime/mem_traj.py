"""把 --sample 的 bin 拉回 PC 分析：不依赖设备侧 --analyze 的筛选逻辑。

为什么要这一步：设备侧 `--refine`/`--analyze` 的判据写死在 C 里，改一次要
重新交叉编译+推送（而且编译期反复踩 `\\n` 被写成真实换行）。bin 格式很简
单（`u32 magic/count/rounds/hz` + `count×u64` 地址表 + 每轮 `u64 t + count×f32`），
拉回本地用 numpy 分析，改判据是秒级的。

用法：
  py mem_traj.py pull /data/local/tmp/hp6.bin .cap/hp6.bin
  py mem_traj.py scan .cap/hp6.bin --min-drop 0.02 --top 20
"""
import subprocess, struct, sys, os
import numpy as np

ADB = os.environ.get("LD_ADB", "D:/leidian/LDPlayer14/adb.exe")
S = os.environ.get("LD_SERIAL", "emulator-5554")
MAGIC = 0x4E525448


def sh(cmd, timeout=600):
    return subprocess.run([ADB, "-s", S, "shell", cmd],
                          capture_output=True, timeout=timeout)


def pull(remote, local):
    os.makedirs(os.path.dirname(os.path.abspath(local)), exist_ok=True)
    with open(local, "wb") as f:
        p = subprocess.run([ADB, "-s", S, "exec-out", "su -c 'cat %s'" % remote],
                           stdout=f, stderr=subprocess.PIPE, timeout=600)
    size = os.path.getsize(local)
    print("%s -> %s  (%.1f MB)" % (remote, local, size / 1048576.0))
    return size


def parse(path):
    with open(path, "rb") as f:
        blob = f.read()
    magic, nc, rounds, hz = struct.unpack_from("<IIII", blob, 0)
    if magic != MAGIC:
        raise ValueError("bad magic 0x%08X" % magic)
    i32 = bool(hz & 0x80000000)
    hz &= 0x7FFFFFFF
    off = 16
    addrs = np.frombuffer(blob, dtype="<u8", count=nc, offset=off)
    off += 8 * nc
    times = []
    vals = np.empty((rounds, nc), dtype=np.float32)
    for r in range(rounds):
        t, = struct.unpack_from("<Q", blob, off)
        off += 8
        vals[r] = np.frombuffer(blob, dtype="<f4", count=nc, offset=off)
        off += 4 * nc
        times.append(t)
    return addrs, vals, np.asarray(times), rounds, hz, i32


def scan(path, min_drop=0.02, top=20, vmin=None, vmax=None):
    addrs, vals, times, rounds, hz, i32 = parse(path)
    print("addrs=%d rounds=%d hz=%d type=%s" % (len(addrs), rounds, hz,
                                                "int32" if i32 else "float"))
    t = (times - times[0]) / 1000.0
    v0 = vals[0]
    vmin_a = vals.min(axis=0)
    drop = v0 - vmin_a
    rise = np.diff(vals, axis=0).max(axis=0)
    # 只保留「有实质下降、且没有明显回升」的地址
    keep = (drop >= min_drop) & (rise <= 1e-6)
    if vmin is not None:
        keep &= (v0 >= vmin)
    if vmax is not None:
        keep &= (v0 <= vmax)
    idx = np.nonzero(keep)[0]
    print("候选 %d 个（判据 drop>=%.3f 且无回升）" % (len(idx), min_drop))
    # 按下降幅度排序
    order = idx[np.argsort(-drop[idx])][:top]
    for i in order:
        row = " ".join("%.4f" % x for x in vals[:, i])
        print("  0x%x   v0=%.5f min=%.5f drop=%.5f" % (addrs[i], v0[i], vmin_a[i], drop[i]))
        print("     轨迹: %s" % row)
    return addrs[idx], vals[:, idx], t


def main():
    if len(sys.argv) < 3:
        print(__doc__)
        return
    cmd = sys.argv[1]
    if cmd == "pull":
        pull(sys.argv[2], sys.argv[3])
    elif cmd == "scan":
        md = 0.02
        top = 20
        for a in sys.argv[3:]:
            if a.startswith("--min-drop="):
                md = float(a.split("=")[1])
            elif a.startswith("--top="):
                top = int(a.split("=")[1])
        scan(sys.argv[2], md, top)
    else:
        print("未知命令", cmd)


if __name__ == "__main__":
    main()
