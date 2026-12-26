"""人工补充知识的存储、WorkBuddy 自动分类与在线提示编译。"""
import json, os, re, threading, time, urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
KB_DIR = os.path.join(ROOT, "knowledge")
ENTRIES_FILE = os.path.join(KB_DIR, "entries.json")
COMPILED_FILE = os.path.join(KB_DIR, "compiled.json")
GATEWAY_PORT_FILE = os.path.expanduser("~/.dsh/tools/deeptutor-bridge/gateway.port")
MODEL = "workbuddy/deepseek-v4.1-flash"
CATEGORIES = {"ninja": "忍者", "scroll": "密卷", "summon": "通灵", "general": "通用操作"}
CAT_ALIASES = {
    "ninja": "ninja", "忍者": "ninja", "忍者技巧": "ninja", "角色": "ninja",
    "scroll": "scroll", "密卷": "scroll", "秘卷": "scroll",
    "summon": "summon", "通灵": "summon", "通灵兽": "summon",
    "general": "general", "通用": "general", "通用操作": "general", "操作": "general", "技巧": "general",
}
LOCK = threading.RLock()
_COMPILED_CACHE = {"key": None, "pack": None}
_NINJA = None

def _ensure_dir():
    os.makedirs(KB_DIR, exist_ok=True)

def _atomic_write(path, obj):
    _ensure_dir()
    tmp = path + ".tmp.%d.%d" % (os.getpid(), int(time.time() * 1000))
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=1)
    for i in range(20):
        try:
            os.replace(tmp, path); return
        except PermissionError:
            time.sleep(0.02 * (i + 1))
    os.replace(tmp, path)

def normalize_category(v):
    s = str(v or "").strip().lower()
    return CAT_ALIASES.get(s) or CAT_ALIASES.get(str(v or "").strip()) or "general"

def ninja_names():
    global _NINJA
    if _NINJA is None:
        try:
            with open(os.path.join(ROOT, "models", "ninja_names.json"), encoding="utf-8") as f:
                _NINJA = json.load(f)
        except Exception:
            _NINJA = {}
    return _NINJA

def _base_resid(x):
    m = re.match(r"(\d+)", str(x or ""))
    return m.group(1) if m else ""

_CLAN_PREFIXES = ("宇智波", "旗木", "漩涡", "千手", "日向", "奈良", "山中", "秋道",
                  "犬冢", "油女", "猿飞", "春野", "药师", "桃地", "鬼灯", "月光", "不知火")
_STOP_ALIASES = {"不动"}

def _name_aliases(name):
    """把「宇智波带土[漂泊浪客]」展开成常用别名，如 漂泊带土 / 漂泊浪客带土。"""
    name = str(name or "").strip()
    if not name: return []
    out = [name]
    m = re.search(r"\[([^\]]+)\]", name)
    base = name.split("[")[0].strip()
    if not m:
        if base in _STOP_ALIASES: return []
        if len(base) >= 2: out.append(base)
        return out
    tag = m.group(1).strip()
    short = base
    for pre in _CLAN_PREFIXES:
        if base.startswith(pre) and len(base) > len(pre):
            short = base[len(pre):]; break
    if short == base:
        # 无姓氏前缀时，用后两字作简称（如 春野樱 -> 春野樱 本身）
        short = base if len(base) <= 3 else base[-2:]
    for a in (tag + short, tag[:2] + short, short + tag):
        if len(a) >= 3 and a not in _STOP_ALIASES: out.append(a)
    return out

def _ninja_tokens(text):
    text = str(text or "")
    nm = ninja_names()
    ids = []
    for k, v in nm.items():
        ks = str(k)
        if ks and re.search(r"(?<!\d)" + re.escape(ks) + r"(?!\d)", text):
            ids.append(_base_resid(ks))
    for k, v in nm.items():
        for a in _name_aliases(str(v)):
            if a and a in text:
                ids.append(_base_resid(k)); break
    return sorted(set(x for x in ids if x))

def _gateway_base():
    port = 8741
    try:
        with open(GATEWAY_PORT_FILE, encoding="utf-8") as f:
            port = int(f.read().strip()) or 8741
    except Exception:
        pass
    return "http://127.0.0.1:%d/v1" % port

def gateway_available():
    try:
        with urllib.request.urlopen(_gateway_base() + "/health", timeout=2) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
            return bool(d.get("ok"))
    except Exception:
        return False

def _extract_json(text):
    s = str(text or "").strip()
    s = re.sub(r"^```(?:json)?\s*", "", s)
    s = re.sub(r"\s*```$", "", s)
    try:
        o = json.loads(s); return o if isinstance(o, dict) else None
    except Exception:
        pass
    m = re.search(r"\{.*\}", s, re.S)
    if not m: return None
    try:
        o = json.loads(m.group(0)); return o if isinstance(o, dict) else None
    except Exception:
        return None

SYSTEM_PROMPT = ("你是火影忍者手游资料分类器。把用户补充的一句话/一段资料分类为以下四类之一："
                 "ninja=特定忍者的机制/连招/应对；scroll=秘卷（密卷）相关；summon=通灵相关；general=通用操作/意识/基础规则。"
                 "只输出一个 JSON 对象，不要 markdown、不要解释："
                 "{\"category\":\"ninja|scroll|summon|general\",\"subject\":\"涉及的具体忍者/秘卷/通灵名称或通用主题，未知填空字符串\","
                 "\"summary\":\"不超过40字的要点\",\"tags\":[\"标签1\",\"标签2\"],\"confidence\":0.0到1.0,\"reason\":\"一句话分类依据\"}")

def classify_text(text):
    """调用本地网关的 workbuddy/deepseek-v4.1-flash 自动分类；失败时退回规则关键字。"""
    text = str(text or "").strip()
    if not text:
        raise ValueError("知识内容不能为空")
    err = ""
    try:
        body = {
            "model": MODEL,
            "messages": [{"role": "system", "content": SYSTEM_PROMPT},
                         {"role": "user", "content": text}],
            "temperature": 0,
            "max_tokens": 500,
            "stream": False,
        }
        req = urllib.request.Request(_gateway_base() + "/chat/completions",
                                     data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
                                     headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=45) as r:
            d = json.loads(r.read().decode("utf-8", "replace"))
        content = d.get("choices", [{}])[0].get("message", {}).get("content", "")
        obj = _extract_json(content)
        if obj:
            cat = normalize_category(obj.get("category"))
            tags = obj.get("tags") or []
            if not isinstance(tags, list): tags = [str(tags)]
            try: conf = float(obj.get("confidence", 0.8))
            except Exception: conf = 0.8
            return {"category": cat, "subject": str(obj.get("subject") or "").strip()[:80],
                    "summary": str(obj.get("summary") or text[:40]).strip()[:200],
                    "tags": [str(x).strip()[:24] for x in tags[:6] if str(x).strip()],
                    "confidence": max(0.0, min(1.0, conf)),
                    "reason": str(obj.get("reason") or "").strip()[:200],
                    "classifier_model": MODEL, "classifier_fallback": False}
        err = "返回内容不是 JSON：" + str(content)[:120]
    except Exception as e:
        err = repr(e)
    # fallback: 关键字规则
    low = text
    if re.search(r"通灵", low): cat = "summon"
    elif re.search(r"秘卷|密卷", low): cat = "scroll"
    elif _ninja_tokens(text): cat = "ninja"
    else: cat = "general"
    return {"category": cat, "subject": ("通用操作" if cat == "general" else ""),
            "summary": text[:60], "tags": ["未自动分类"], "confidence": 0.35,
            "reason": "大模型不可用，按关键词兜底：" + err[:120],
            "classifier_model": "heuristic", "classifier_fallback": True}

def _load_entries():
    try:
        with open(ENTRIES_FILE, encoding="utf-8") as f:
            o = json.load(f)
        if isinstance(o, dict) and isinstance(o.get("entries"), list): return o["entries"]
        if isinstance(o, list): return o
    except Exception:
        pass
    return []

def list_entries():
    with LOCK:
        es = _load_entries()
    order = {"pending": 0, "active": 1, "disabled": 2, "rejected": 3}
    es = sorted(es, key=lambda x: (order.get(x.get("status") or ("active" if x.get("enabled", True) else "disabled"), 2),
                                   -float(x.get("updated_ts") or x.get("created_ts") or 0),
                                   str(x.get("updated_at") or x.get("created_at") or "")))
    return es

def _save_entries(es):
    _atomic_write(ENTRIES_FILE, {"version": 1, "updated": time.time(), "entries": es})

def _new_id():
    return "k%d%03d" % (int(time.time() * 1000), int(time.time() * 1000) % 1000)

def _now_str():
    return time.strftime("%Y-%m-%d %H:%M:%S")

def _weights_from_text(text):
    text = str(text or "")
    patterns = {
        9: ["普攻", "普通攻击", "平A", "平a"],
        10: ["一技能", "技能一", "技能1", "1技能"],
        11: ["二技能", "技能二", "技能2", "2技能", "子技能"],
        12: ["三技能", "技能三", "技能3", "3技能", "奥义", "大招"],
        13: ["替身"],
        15: ["通灵"],
        16: ["秘卷", "密卷"],
    }
    out = {}
    for action, pats in patterns.items():
        for pat in pats:
            for m in re.finditer(re.escape(pat), text):
                pre = text[max(0, m.start() - 6):m.start()]
                neg = bool(re.search(r"不|别|勿|避免|不要|不能|少|忌", pre))
                ctx = text[max(0, m.start() - 8):min(len(text), m.end() + 8)]
                emph = bool(re.search(r"优先|先手|接|连|顶|打断|反打|必|核心|推荐|先放|抓", ctx))
                w = 0.30 * (1.25 if emph else 1.0)
                if neg: w = -w
                out[action] = max(-0.9, min(0.9, out.get(action, 0.0) + w))
    return {str(k): round(v, 4) for k, v in out.items() if abs(v) > 1e-6}

def compile_entries(es=None):
    if es is None: es = list_entries()
    active = [e for e in es if e.get("enabled", True) and (e.get("status") or "active") == "active"]
    counts = {k: 0 for k in CATEGORIES}
    rules = []
    for e in es:
        cat = normalize_category(e.get("category"))
        counts[cat] = counts.get(cat, 0) + 1
    for e in active:
        text = str(e.get("text") or "")
        cat = normalize_category(e.get("category"))
        weights = _weights_from_text(text)
        if not weights: continue
        scope = []
        for x in (e.get("scope_ninja") or []):
            b = _base_resid(x)
            if b and b not in scope: scope.append(b)
        if not scope and cat == "ninja":
            scope = _ninja_tokens(text + " " + str(e.get("subject") or ""))
        rules.append({"entry_id": e.get("id"), "category": cat,
                      "scope_ninja": scope, "weights": weights})
    pack = {"version": 1, "updated": time.time(), "updated_str": _now_str(),
            "count": len(es), "active": len(active), "counts": counts, "rules": rules}
    try:
        _atomic_write(COMPILED_FILE, pack)
    except Exception:
        pass
    _COMPILED_CACHE["key"] = None; _COMPILED_CACHE["pack"] = pack
    return pack

def load_compiled(force=False):
    with LOCK:
        try: ek = os.path.getmtime(ENTRIES_FILE)
        except Exception: ek = 0
        try: ck = os.path.getmtime(COMPILED_FILE)
        except Exception: ck = 0
        key = (ek, ck)
        if not force and _COMPILED_CACHE["key"] == key and _COMPILED_CACHE["pack"] is not None:
            return _COMPILED_CACHE["pack"]
        if ck >= ek and ck > 0:
            try:
                with open(COMPILED_FILE, encoding="utf-8") as f:
                    pack = json.load(f)
                if isinstance(pack, dict):
                    _COMPILED_CACHE["key"] = key; _COMPILED_CACHE["pack"] = pack
                    return pack
            except Exception:
                pass
        return compile_entries()

def summary():
    es = list_entries()
    counts = {k: 0 for k in CATEGORIES}
    for e in es:
        cat = normalize_category(e.get("category")); counts[cat] = counts.get(cat, 0) + 1
    pack = load_compiled()
    st = [e.get("status") or ("active" if e.get("enabled", True) else "disabled") for e in es]
    return {"count": len(es), "active": sum(1 for s in st if s == "active"),
            "pending": sum(1 for s in st if s == "pending"),
            "rejected": sum(1 for s in st if s == "rejected"),
            "counts": counts, "rules": len(pack.get("rules") or []), "model": MODEL}

def payload():
    return {"ok": True, "model": MODEL, "gateway": gateway_available(),
            "categories": CATEGORIES, "entries": list_entries(),
            "summary": summary(), "compiled": load_compiled()}

def add_entry(text, category=None, subject=None, summary_text=None, tags=None):
    text = str(text or "").strip()
    if not text: raise ValueError("知识内容不能为空")
    if len(text) > 4000: raise ValueError("知识内容太长（最多 4000 字）")
    manual = category not in (None, "", "auto")
    if manual:
        cat = normalize_category(category)
        cls = {"category": cat, "subject": str(subject or "").strip(),
               "summary": str(summary_text or text[:60]).strip(), "tags": list(tags or []),
               "confidence": 1.0, "reason": "人工指定分类", "classifier_model": "manual", "classifier_fallback": False}
    else:
        cls = classify_text(text)
    if subject is not None and str(subject).strip(): cls["subject"] = str(subject).strip()[:80]
    if summary_text is not None and str(summary_text).strip(): cls["summary"] = str(summary_text).strip()[:200]
    if tags is not None: cls["tags"] = [str(x).strip()[:24] for x in tags if str(x).strip()][:6]
    e = {"id": _new_id(), "text": text, "category": cls["category"],
         "subject": cls.get("subject") or "", "summary": cls.get("summary") or text[:60],
         "tags": cls.get("tags") or [], "confidence": cls.get("confidence", 0.8),
         "reason": cls.get("reason") or "", "classifier_model": cls.get("classifier_model") or MODEL,
         "classifier_fallback": bool(cls.get("classifier_fallback")),
         "source": "manual", "enabled": True, "status": "active",
         "created_ts": time.time(), "updated_ts": time.time(),
         "created_at": _now_str(), "updated_at": _now_str()}
    with LOCK:
        es = _load_entries(); es.append(e); _save_entries(es); compile_entries(es)
    return e

def add_pending_entry(candidate, source="auto_extract", source_files=None, trigger="train", model=None):
    """写入一条待审批知识；不参与 compiled 在线规则，等待人工通过。"""
    candidate = candidate or {}
    text = str(candidate.get("text") or "").strip()
    if not text: return None
    if len(text) > 2000: text = text[:2000]
    cat = normalize_category(candidate.get("category"))
    subj = str(candidate.get("subject") or "").strip()[:80]
    summ = str(candidate.get("summary") or text[:60]).strip()[:200]
    tags = candidate.get("tags") or []
    if not isinstance(tags, list): tags = [str(tags)]
    tags = [str(x).strip()[:24] for x in tags[:6] if str(x).strip()]
    try: conf = max(0.0, min(1.0, float(candidate.get("confidence", 0.6))))
    except Exception: conf = 0.6
    with LOCK:
        es = _load_entries()
        norm = lambda s: re.sub(r"\s+", "", str(s or "").lower())
        nt = norm(text)
        for e in es:
            if norm(e.get("text")) == nt and norm(e.get("subject")) == norm(subj):
                return {"duplicate": True, "id": e.get("id")}
        e = {"id": _new_id(), "text": text, "category": cat,
             "subject": subj, "summary": summ, "tags": tags,
             "confidence": conf,
             "reason": str(candidate.get("reason") or "自动从训练对局统计提取，等待人工审批")[:200],
             "classifier_model": str(candidate.get("classifier_model") or model or MODEL),
             "classifier_fallback": bool(candidate.get("classifier_fallback")),
             "source": source, "source_files": list(source_files or []),
             "scope_ninja": [str(x) for x in (candidate.get("scope_ninja") or []) if str(x).strip()],
             "extract_trigger": trigger,
             "enabled": False, "status": "pending",
             "created_ts": time.time(), "updated_ts": time.time(),
             "created_at": _now_str(), "updated_at": _now_str()}
        es.append(e); _save_entries(es); compile_entries(es)
        return e

def update_entry(eid, patch):
    if not eid: raise ValueError("缺少条目 id")
    with LOCK:
        es = _load_entries(); target = None
        for e in es:
            if e.get("id") == eid: target = e; break
        if target is None: raise ValueError("找不到知识条目")
        patch = patch or {}
        if "text" in patch:
            t = str(patch.get("text") or "").strip()
            if not t: raise ValueError("知识内容不能为空")
            target["text"] = t
        cat = patch.get("category", None)
        need_reclass = bool(patch.get("reclassify"))
        manual = cat not in (None, "", "auto")
        if need_reclass or (manual and normalize_category(cat) != target.get("category")):
            if manual and not need_reclass:
                target["category"] = normalize_category(cat)
                target["classifier_model"] = "manual"; target["classifier_fallback"] = False
            else:
                cls = classify_text(target.get("text"))
                target.update(category=cls["category"], subject=cls.get("subject") or "",
                              summary=cls.get("summary") or target.get("text", "")[:60],
                              tags=cls.get("tags") or [], confidence=cls.get("confidence", 0.8),
                              reason=cls.get("reason") or "", classifier_model=cls.get("classifier_model") or MODEL,
                              classifier_fallback=bool(cls.get("classifier_fallback")))
        for k in ("subject", "summary", "tags"):
            if k in patch: target[k] = patch[k]
        cur_status = target.get("status") or ("active" if target.get("enabled", True) else "disabled")
        if "status" in patch and patch.get("status") in ("pending", "active", "rejected", "disabled"):
            target["status"] = patch["status"]
            target["enabled"] = patch["status"] == "active"
        elif "enabled" in patch:
            if cur_status in ("pending", "rejected"):
                target["enabled"] = False
            else:
                target["enabled"] = bool(patch["enabled"])
                target["status"] = "active" if target["enabled"] else "disabled"
        target["updated_at"] = _now_str()
        target["updated_ts"] = time.time()
        _save_entries(es); compile_entries(es)
        return target

def approve_entry(eid):
    return update_entry(eid, {"status": "active"})

def reject_entry(eid):
    return update_entry(eid, {"status": "rejected"})

def delete_entry(eid):
    with LOCK:
        es = _load_entries(); es2 = [e for e in es if e.get("id") != eid]
        if len(es2) == len(es): raise ValueError("找不到知识条目")
        _save_entries(es2); compile_entries(es2)
        return {"deleted": eid}

def bias_for_row(row, pack=None):
    if pack is None: pack = load_compiled()
    weights = {}
    cur_ids = set()
    nja = row.get("ninja") if isinstance(row, dict) else None
    if isinstance(nja, (list, tuple)) and nja:
        cur_ids.add(_base_resid(nja[0]))
    for rule in pack.get("rules") or []:
        scope = rule.get("scope_ninja") or []
        if rule.get("category") == "ninja" and scope and not (cur_ids & set(scope)):
            continue
        for k, v in (rule.get("weights") or {}).items():
            try: a = int(k)
            except Exception: continue
            weights[a] = weights.get(a, 0.0) + float(v)
    out = [0.0] * 17
    for a, v in weights.items():
        if 0 <= a < 17: out[a] = max(-1.2, min(1.2, v))
    return out

def active_bias(row):
    return bias_for_row(row, load_compiled())
