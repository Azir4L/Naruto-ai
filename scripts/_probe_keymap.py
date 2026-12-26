
import sys, os, json
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(os.path.join(ROOT, "runtime"))
import human_rec as HR
os.environ.setdefault("NRT_ADB", r"D:\leidian\LDPlayer14\adb.exe")
os.environ.setdefault("NRT_SERIAL", "emulator-5554")
print("KMP_DIRS:", HR.KMP_DIRS)
print("KMP_GLOBS:", HR.KMP_GLOBS)
print("find_kmp:", HR.find_kmp())
km, src, st = HR.resolve_keymap()
print("source:", src)
print("stats:", json.dumps(st, ensure_ascii=False))
print("keymap:", json.dumps(km, ensure_ascii=False))
