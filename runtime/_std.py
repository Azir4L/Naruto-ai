import sys, os, subprocess
sys.path.insert(0, os.getcwd())
import relaunch as R
p = subprocess.run([R.ADB, "-s", R.S, "shell",
                    "logcat -d -t 200 -v brief 2>/dev/null | grep -aiE 'MSDK|Auth|KiHan|WebView' | tail -30"],
                   capture_output=True)
print(p.stdout.decode("utf-8", "replace")[-3000:])
