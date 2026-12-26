
import sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
import nrt_actions as A
print("NUM_ACTIONS", A.NUM_ACTIONS)
names = [A.name_of(i) for i in range(A.NUM_ACTIONS)]
for i,n in enumerate(names):
    print(i, n)
