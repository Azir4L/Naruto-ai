
import sys, os
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "runtime"))
os.chdir(os.path.join(ROOT, "runtime"))
import mumu_win as MW
h = MW.find_device_window()
print("hwnd:", h)
if h:
    print("title:", MW.window_title(h))
    print("class:", MW.window_class(h))
    print("client:", MW.client_rect(h))
    print("content:", MW.content_rect(h))
import json
km = MW.resolve_keymap() if hasattr(MW,'resolve_keymap') else None
print("resolve_keymap in mumu_win:", hasattr(MW,'resolve_keymap'))
