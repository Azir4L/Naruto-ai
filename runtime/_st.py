import sys, os
sys.path.insert(0, os.getcwd())
import relaunch as R, nrtread as NR
p = R.pid(); print("pid", p)
if p:
    print("focus", R.focus())
    rd = NR.open_reader()
    print("reader pid", rd.pid())
    import pos_live as PM
    print("pos", PM.read())
    rd.close()
