import sys, os, subprocess
sys.path.insert(0, os.getcwd())
import relaunch as R
p = subprocess.run([R.ADB, "-s", R.S, "shell", "logcat -d -t 400 -v brief"],
                   capture_output=True)
txt = p.stdout.decode("utf-8", "replace")
lines = [l for l in txt.splitlines() if any(k in l.lower() for k in
         ("msdk", "auth", "login", "qq", "webview", "kihan"))]
print("total lines %d, matched %d" % (len(txt.splitlines()), len(lines)))
print("\n".join(lines[-40:])[-3000:])
