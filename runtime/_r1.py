import subprocess, time, relaunch as R, nrtread as NR
print("devices:", subprocess.run([R.ADB,"-s",R.S,"devices"],capture_output=True,text=True).stdout.strip().splitlines()[-1:])
p = R.pid(); print("pid", p, "focus", R.focus()[:70])
print("uptime:", (R.su("cat /proc/uptime").stdout or "").strip())
im = R.shot("now5"); print("shot", im.shape)
