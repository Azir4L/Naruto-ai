import subprocess, relaunch as R
p = subprocess.run([R.ADB, "-s", R.S, "shell", "logcat -d -v threadtime"],
                   capture_output=True, timeout=300)
raw = p.stdout.decode("utf-8", "replace")
lines = raw.split("\n")
print("total", len(lines))
keys = ("lmkd", "lowmemory", "KiHan", "SIGSEGV", "Fatal", "tersafe", "ANR", "kill")
hit = [ln for ln in lines if any(k in ln for k in keys)]
print("hits", len(hit))
for ln in hit[-50:]:
    print(ln[:185])
