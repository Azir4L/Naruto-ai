import subprocess, relaunch as R, hp_bar as HB
print("devices:", subprocess.run([R.ADB,"-s",R.S,"devices"],capture_output=True,text=True).stdout.strip().splitlines()[-1:])
p = R.pid(); print("pid", p, "focus", R.focus()[:70])
print("uptime:", (R.su("cat /proc/uptime").stdout or "").strip())
im = R.shot("s0"); print("shot", im.shape)
print("red self=%.3f opp=%.3f" % (HB.red_ratio(im,*HB.SELF_X), HB.red_ratio(im,*HB.OPP_X)))
