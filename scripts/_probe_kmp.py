
import json, sys, os
p = r"D:\leidian\LDPlayer14\vms\customizeConfigs\com.tencent.KiHan_2560x1440(火影).kmp"
doc = json.load(open(p, encoding="utf-8-sig"))
maps = doc.get("keyboardMappings") or []
print("total entries:", len(maps))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "runtime"))
import mumu_win as MW
for m in maps:
    d = m.get("data") or {}
    cls = m.get("class") or ""
    key = d.get("key")
    desc = d.get("description")
    nm = MW.vk_name(key) if isinstance(key,int) else "-"
    print(f"{cls:26s} key={nm:8s} desc={desc!r}")
