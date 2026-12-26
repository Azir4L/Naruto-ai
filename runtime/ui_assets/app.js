(function () {
  'use strict';
  const $ = function (id) { return document.getElementById(id); };
  const qsa = function (s, r) { return Array.prototype.slice.call((r || document).querySelectorAll(s)); };
  const esc = function (v) {
    return String(v == null ? '' : v).replace(/[&<>"']/g, function (c) {
      return c === '&' ? '&amp;' : c === '<' ? '&lt;' : c === '>' ? '&gt;' : c === '"' ? '&quot;' : '&#39;';
    });
  };
  const num = function (v, d) {
    if (v === null || v === undefined || v === '' || isNaN(Number(v))) return d === undefined ? '--' : Number(d).toFixed(0);
    return Number(v).toLocaleString('en-US', { minimumFractionDigits: d || 0, maximumFractionDigits: d || 0 });
  };
  const pct = function (v) {
    if (v === null || v === undefined || isNaN(Number(v))) return '--';
    return Math.round(Number(v) * 100) + '%';
  };
  const clamp = function (v, a, b) { return Math.max(a, Math.min(b, Number(v) || 0)); };
  const fmtDur = function (s) {
    if (s === null || s === undefined || isNaN(Number(s))) return '--';
    s = Number(s);
    if (s < 60) return s.toFixed(1) + 's';
    const m = Math.floor(s / 60);
    return m + 'm' + Math.round(s % 60) + 's';
  };
  const shortTime = function (s) {
    if (!s) return '--';
    const t = String(s);
    return t.length >= 16 ? t.slice(5, 16) : t;
  };
  const shortSession = function (s) {
    if (!s) return '—';
    const t = String(s);
    return t.length > 22 ? '…' + t.slice(-20) : t;
  };
  const setText = function (el, txt) {
    if (!el) return;
    txt = String(txt);
    if (el.textContent !== txt) el.textContent = txt;
  };
  const setHTML = function (el, sig, html) {
    if (!el) return;
    if (el.__sig !== sig) { el.__sig = sig; el.innerHTML = html; }
  };
  const setClass = function (el, cls, on) {
    if (el) el.classList.toggle(cls, !!on);
  };

  const DEFAULT_PREFS = { accent: 'ember', silk: true, glass: true, motion: true, lowPower: false, onTop: false, logFollow: true };
  let prefs = Object.assign({}, DEFAULT_PREFS);
  try { prefs = Object.assign(prefs, JSON.parse(localStorage.getItem('nr_ui_prefs') || '{}')); } catch (e) {}
  const savePrefs = function () { try { localStorage.setItem('nr_ui_prefs', JSON.stringify(prefs)); } catch (e) {} };

  const ACTION_CN = ['上', '右上', '右', '右下', '下', '左下', '左', '左上', '静止', '普攻', '一技能', '二技能', '三技能', '替身', '子技能', '通灵', '秘卷'];
  const ACTION_NAME = ['N', 'NE', 'E', 'SE', 'S', 'SW', 'W', 'NW', 'still', 'attack', 'skill1', 'skill2', 'skill3', 'substitute', 'extra', 'summon', 'scroll'];
  const CD_LABELS = { attack: '普攻', skill1: '一技能', skill2: '二技能', skill3: '三技能', ult: '奥义', sub: '替身', sub2: '子技能', summon: '通灵', scroll: '秘卷' };
  const CD_ORDER = ['attack', 'skill1', 'skill2', 'skill3', 'ult', 'sub', 'summon', 'scroll', 'sub2'];

  const S = {
    overview: null,
    page: 'home',
    refreshing: false,
    refreshTimer: null,
    offline: false,
    logs: { events: [], job: null, loaded: false },
    logTab: 'events',
    logSearch: '',
    games: { filter: 'all', search: '', selected: new Set(), drawer: null },
    kb: { loaded: false, data: null, editing: null, saving: false },
    palette: { open: false, items: [], idx: 0 },
    settingsTimer: null,
    desktop: false
  };

  async function api(path, opts) {
    opts = opts || {};
    const init = { method: opts.body ? 'POST' : 'GET', headers: {} };
    if (opts.body) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.body); }
    let res;
    try { res = await fetch(path, init); } catch (e) { throw new Error('无法连接控制台服务'); }
    let j = null;
    try { j = await res.json(); } catch (e) {}
    if (!res.ok || (j && j.ok === false)) {
      throw new Error((j && (j.error || j.msg)) || ('请求失败 HTTP ' + res.status));
    }
    return j || {};
  }

  function toast(msg, kind) {
    const box = $('toasts');
    if (!box) return;
    const el = document.createElement('div');
    el.className = 'toast ' + (kind || '');
    el.innerHTML = '<i class="dot ' + (kind === 'ok' ? 'on' : kind === 'err' ? 'hot' : 'warn') + '"></i><span>' + esc(msg) + '</span>';
    box.appendChild(el);
    setTimeout(function () { el.classList.add('out'); setTimeout(function () { el.remove(); }, 280); }, 3200);
  }

  async function withBtn(btn, fn) {
    if (!btn || btn.disabled) return;
    btn.classList.add('busy');
    try { await fn(); } catch (e) { toast(e.message || String(e), 'err'); }
    finally { btn.classList.remove('busy'); }
  }

  function pyApi(name) {
    const args = Array.prototype.slice.call(arguments, 1);
    try {
      if (window.pywebview && window.pywebview.api && typeof window.pywebview.api[name] === 'function') {
        return Promise.resolve(window.pywebview.api[name].apply(window.pywebview.api, args)).catch(function () {});
      }
    } catch (e) {}
    return Promise.resolve(null);
  }

  /* ---------------- prefs / appearance ---------------- */
  function applyPrefs() {
    document.body.dataset.accent = prefs.accent || 'ember';
    const lp = !!prefs.lowPower;
    document.body.classList.toggle('low-power', lp);
    document.body.classList.toggle('no-glass', !prefs.glass || lp);
    document.body.classList.toggle('no-silk', !prefs.silk || lp);
    document.body.classList.toggle('reduce-motion', !prefs.motion || lp);
    qsa('.swatch').forEach(function (b) { b.classList.toggle('active', b.dataset.accent === prefs.accent); });
    const map = { prefSilk: prefs.silk, prefGlass: prefs.glass, prefMotion: prefs.motion, prefLowPower: prefs.lowPower, setOnTop: prefs.onTop, logFollow: prefs.logFollow };
    Object.keys(map).forEach(function (id) { const el = $(id); if (el) el.checked = !!map[id]; });
    ['prefSilk', 'prefGlass', 'prefMotion'].forEach(function (id) { const el = $(id); if (el) el.disabled = lp; });
  }

  function setAccent(accent, ev) {
    if (!accent || accent === prefs.accent) return;
    const change = function () { prefs.accent = accent; savePrefs(); applyPrefs(); };
    if (document.startViewTransition && prefs.motion && !prefs.lowPower) {
      let x = window.innerWidth / 2, y = 0;
      if (ev && typeof ev.clientX === 'number') { x = ev.clientX; y = ev.clientY; }
      const rr = Math.hypot(Math.max(x, window.innerWidth - x), Math.max(y, window.innerHeight - y)) + 24;
      document.documentElement.style.setProperty('--rx', x + 'px');
      document.documentElement.style.setProperty('--ry', y + 'px');
      document.documentElement.style.setProperty('--rr', rr + 'px');
      document.documentElement.classList.add('reveal');
      const vt = document.startViewTransition(change);
      if (vt && vt.finished) vt.finished.finally(function () { document.documentElement.classList.remove('reveal'); });
      else setTimeout(function () { document.documentElement.classList.remove('reveal'); }, 700);
    } else change();
  }

  function updateRange(el) {
    if (!el) return;
    const min = Number(el.min || 0), max = Number(el.max || 100), val = Number(el.value || 0);
    const p = max > min ? ((val - min) / (max - min)) * 100 : 50;
    el.style.setProperty('--p', p + '%');
  }

  /* ---------------- navigation ---------------- */
  const PAGE_TITLES = { home: '驾驶舱', games: '对局库', train: '训练', logs: '日志', knowledge: '知识库', settings: '设置' };
  function moveNavIndicator() {
    const active = document.querySelector('.nav-item.active');
    const ind = $('navIndicator');
    if (!active || !ind) return;
    ind.style.height = active.offsetHeight + 'px';
    ind.style.transform = 'translateY(' + active.offsetTop + 'px)';
  }
  function go(page, opts) {
    opts = opts || {};
    if (!PAGE_TITLES[page]) page = 'home';
    if (page === S.page && !opts.force) { if (opts.hash !== false) history.replaceState(null, '', '#' + page); return; }
    const change = function () {
      S.page = page;
      qsa('.nav-item').forEach(function (b) { b.classList.toggle('active', b.dataset.page === page); });
      qsa('.page').forEach(function (p) { p.classList.toggle('active', p.id === 'page-' + page); });
      setText($('tbPageName'), PAGE_TITLES[page]);
      const main = $('main'); if (main) main.scrollTop = 0;
      moveNavIndicator();
      if (page === 'logs') loadLogs();
      if (page === 'knowledge') loadKnowledge();
      if (S.overview) {
        if (page === 'games') renderGames(S.overview);
        if (page === 'train') { renderTrain(S.overview); renderModels(S.overview); }
        if (page === 'settings') renderSettings(S.overview);
      }
    };
    if (!opts.novt && document.startViewTransition && prefs.motion && !prefs.lowPower) {
      document.startViewTransition(change);
    } else change();
    if (opts.hash !== false) history.replaceState(null, '', '#' + page);
  }

  /* ---------------- header / status ---------------- */
  function setDot(el, cls) {
    if (!el) return;
    el.className = 'dot' + (cls ? ' ' + cls : '');
  }
  function aiStateText(ai, run) {
    if (!run) return '待命';
    const st = String((ai && ai.state) || '').toLowerCase();
    if (st === 'attached' || st === 'control') return '决策中';
    if (st === 'waiting' || st === 'searching') return '等待对局';
    if (st === 'error') return '异常';
    return st || '运行中';
  }
  function renderChrome(o) {
    const procs = o.processes || {}, live = o.live || {}, ai = o.ai || {};
    const col = procs.collector || {}, aiP = procs.ai || {}, hud = procs.hud || {};
    const colRun = !!col.running, colRec = !!live.recording, aiRun = !!aiP.running, hudRun = !!hud.running;
    setDot($('sideEmuDot'), o.emulator ? 'on' : 'off');
    setText($('sideEmuText'), o.emulator ? '在线' : '离线');
    setDot($('sideGameDot'), o.game_alive ? 'on' : 'off');
    setText($('sideGameText'), o.game_alive ? '运行中' : '未运行');
    setDot($('sideColDot'), colRec ? 'hot' : colRun ? 'warn' : 'off');
    setText($('sideColText'), colRec ? '录制中' : colRun ? '待命' : '待命');
    setDot($('sideAiDot'), aiRun ? 'on' : 'off');
    setText($('sideAiText'), aiStateText(ai, aiRun));

    setDot($('tbColDot'), colRec ? 'hot' : colRun ? 'on' : 'off');
    setText($('tbColText'), colRec ? '采集录制中' : colRun ? '采集器待命' : '采集器未运行');
    setDot($('tbAiDot'), aiRun ? (ai.state === 'attached' ? 'hot' : 'on') : 'off');
    setText($('tbAiText'), aiRun ? 'AI ' + aiStateText(ai, aiRun) : 'AI 待命');

    setDot($('ctlColDot'), colRec ? 'hot' : colRun ? 'on' : 'off');
    setText($('ctlColDesc'), colRec ? ('录制中 · ' + (live.session || '') + ' · ' + (live.rows || 0) + ' 拍') : colRun ? '进程已启动，等待进入对局' : '未运行');
    setDot($('ctlAiDot'), aiRun ? 'on' : 'off');
    setText($('ctlAiDesc'), aiRun ? ((ai.mode === 'observe' ? '仅观察' : '接管按键') + ' · ' + (ai.ckpt_name || ai.model || '模型')) : '未运行');
    setDot($('ctlHudDot'), hudRun ? 'on' : 'off');
    setText($('ctlHudDesc'), hudRun ? ('运行中 · pid ' + (hud.pid || '?')) : '未运行');
    const hudPill = $('ctlHudPill');
    if (hudPill) { hudPill.className = 'pill ' + (hudRun ? 'good' : ''); setText(hudPill, hudRun ? '运行中' : '待命'); }

    const homeCollectBtn = $('btnHomeCollect');
    if (homeCollectBtn) {
      const key = colRun ? 'stop' : 'start';
      if (homeCollectBtn.__state !== key) {
        homeCollectBtn.__state = key;
        homeCollectBtn.innerHTML = '<svg class="ic"><use href="#i-' + (colRun ? 'stop' : 'play') + '"/></svg><span>' + (colRun ? '停止采集' : '启动采集') + '</span>';
        homeCollectBtn.classList.toggle('ghost', colRun);
      }
    }
    const startHud = $('btnHudStart'), stopHud = $('btnHudStop');
    if (startHud) startHud.disabled = hudRun;
    if (stopHud) stopHud.disabled = !hudRun;
    const ctlColPill = $('ctlColPill'); if (ctlColPill) { ctlColPill.className = 'pill ' + (colRec ? 'hot' : colRun ? 'good' : ''); setText(ctlColPill, colRec ? '录制中' : colRun ? '运行中' : '待命'); }
    const ctlAiPill = $('ctlAiPill'); if (ctlAiPill) { ctlAiPill.className = 'pill ' + (aiRun ? 'good' : ''); setText(ctlAiPill, aiRun ? aiStateText(ai, aiRun) : '待命'); }
    const sideBtn = $('sideOpenRoot');
    if (sideBtn && sideBtn.__bound !== true) sideBtn.__bound = true;
  }

  /* ---------------- AI ---------------- */
  function compatibleModels(o) {
    return (o.models || []).filter(function (m) { return m && m.compatible; });
  }
  function modelLabel(m) {
    const meta = m.meta || {};
    let extra = '';
    const acc = meta.val_balacc !== undefined ? meta.val_balacc : (meta.bal_acc !== undefined ? meta.bal_acc : (meta.val_acc !== undefined ? meta.val_acc : meta.acc));
    if (acc !== undefined && acc !== null && !isNaN(Number(acc))) {
      extra = ' · ' + (Number(acc) > 1.5 ? Number(acc).toFixed(1) + '%' : (Number(acc) * 100).toFixed(1) + '%');
    }
    return (m.file || m.rel || 'model') + extra;
  }
  function renderModelsSelect(o) {
    const sel = $('aiModel');
    if (!sel) return;
    const s = o.settings || {};
    const comp = compatibleModels(o).slice().sort(function (a, b) { return String(b.mtime || '').localeCompare(String(a.mtime || '')); });
    const sig = comp.map(function (m) { return m.rel; }).join('|') + '::' + (s.ai_model || '');
    if (sel.__sig !== sig) {
      sel.__sig = sig;
      let html = '';
      if (!comp.length) html = '<option value="">暂无可用模型</option>';
      else {
        comp.forEach(function (m) { html += '<option value="' + esc(m.rel) + '">' + esc(modelLabel(m)) + '</option>'; });
      }
      sel.innerHTML = html;
      if (comp.length) {
        const has = comp.some(function (m) { return m.rel === s.ai_model; });
        sel.value = has ? s.ai_model : comp[0].rel;
      }
      sel.disabled = !comp.length;
    }
    const cur = comp.find(function (m) { return m.rel === sel.value; }) || comp[0];
    const hint = $('aiModelHint');
    if (hint) {
      if (!comp.length) setText(hint, '需要 35 维状态/忍者身份/秘卷通灵特征/动作历史且至少 17 类输出；请先训练或放入 ckpt/。');
      else if (cur) {
        const meta = cur.meta || {};
        const bits = [];
        if (meta.epochs !== undefined) bits.push('epochs ' + meta.epochs);
        if (meta.val_balacc !== undefined) bits.push('验证平衡准确率 ' + (Number(meta.val_balacc) <= 1.5 ? (Number(meta.val_balacc) * 100).toFixed(1) + '%' : Number(meta.val_balacc).toFixed(1) + '%'));
        if (meta.samples !== undefined) bits.push('样本 ' + meta.samples);
        bits.push(cur.mtime || '');
        setText(hint, bits.filter(Boolean).join(' · ') || (cur.rel || ''));
      }
    }
    return comp;
  }
  function renderAI(o) {
    const ai = o.ai || {}, procs = o.processes || {}, s = o.settings || {};
    const run = !!((procs.ai || {}).running);
    const hasAction = ai.action !== null && ai.action !== undefined && ai.action !== '';
    const conf = hasAction ? clamp(ai.confidence, 0, 1) : 0;
    const arc = $('confArc');
    const C = 2 * Math.PI * 50;
    if (arc) arc.style.strokeDashoffset = String(C * (1 - conf));
    const ring = $('confRing');
    if (ring) { ring.classList.toggle('active', run && (ai.state === 'attached' || hasAction)); ring.style.setProperty('--p', conf); }
    const actEl = $('aiAction');
    let actionText = '待命';
    if (run) actionText = ai.state === 'waiting' || ai.state === 'searching' ? '等待对局' : (hasAction ? (ACTION_CN[Number(ai.action)] || ai.action_name || '—') : aiStateText(ai, run));
    setText(actEl, actionText);
    setText($('aiActionSub'), hasAction ? (ai.gated ? 'CD 门控回退 · ' + (ai.action_name || '') : (ai.action_name || '决策输出')) : (run ? '等待有效观测' : '等待 AI 启动'));
    setText($('confValue'), hasAction ? Math.round(conf * 100) + '%' : '--');
    setText($('aiReason'), ai.reason || (run ? 'AI 进程已启动，等待对局接入…' : '尚未启动。'));
    const badge = $('aiBadge'), badgeTxt = $('aiBadgeText');
    if (badge) {
      const cls = run ? (ai.state === 'attached' || hasAction ? 'live' : 'warn') : '';
      if (badge.__cls !== cls) { badge.__cls = cls; badge.className = 'badge ' + cls; }
    }
    setText(badgeTxt, run ? aiStateText(ai, run) : '待命');
    setText($('aiGateTag'), s.ai_gate_cd ? 'CD 门控 已启用' : 'CD 门控 未启用');
    setText($('aiStatFps'), ai.fps !== undefined && ai.fps !== null ? Number(ai.fps).toFixed(1) : '--');
    setText($('aiStatConf'), hasAction ? Math.round(conf * 100) : '--');
    setText($('aiStatDec'), ai.decisions !== undefined ? num(ai.decisions) : '0');
    setText($('aiStatSession'), shortSession(ai.session));

    const top = Array.isArray(ai.top3) ? ai.top3 : [];
    const topEl = $('aiTop3');
    if (topEl) {
      const rows = [];
      for (let i = 0; i < 3; i++) {
        const it = top[i];
        if (Array.isArray(it)) {
          const idx = Number(it[0]); const name = ACTION_CN[idx] || String(it[1] || '');
          const p = clamp(it[2], 0, 1);
          rows.push({ name: name, p: p, raw: it[1] || '' });
        } else rows.push({ name: '—', p: 0, raw: '' });
      }
      const sig = rows.map(function (r) { return r.name + ':' + r.p.toFixed(3); }).join('|');
      if (topEl.__sig !== sig) {
        topEl.__sig = sig;
        let html = '';
        rows.forEach(function (r, i) {
          html += '<div class="t3-row"><span class="t3-name">' + esc(i + 1 + '. ' + r.name) + '</span><span class="t3-track"><span class="t3-fill" style="width:' + (r.p * 100).toFixed(1) + '%"></span></span><span class="t3-p">' + (top.length ? (r.p * 100).toFixed(1) + '%' : '—') + '</span></div>';
        });
        topEl.innerHTML = html;
      }
    }

    const comp = renderModelsSelect(o);
    const seg = $('aiModeSeg');
    if (seg) {
      const mode = s.ai_mode || 'control';
      qsa('button', seg).forEach(function (b) { b.classList.toggle('active', b.dataset.mode === mode); });
    }
    const modeHint = $('aiModeHint');
    if (modeHint) {
      let h = (s.ai_mode === 'observe') ? '仅观察：只推理并写状态，不发送按键。' : '接管按键：AI 会向模拟器发送操作。';
      if (run && ai.mode && ai.mode !== s.ai_mode) h += ' 当前进程模式为' + (ai.mode === 'observe' ? '仅观察' : '接管按键') + '，修改会在下次启动生效。';
      setText(modeHint, h);
    }
    const gate = $('aiGateCd');
    if (gate && document.activeElement !== gate) gate.checked = !!s.ai_gate_cd;
    const btnStart = $('btnAiStart'), btnStop = $('btnAiStop');
    if (btnStart) { btnStart.disabled = run || !comp.length; }
    if (btnStop) { btnStop.disabled = !run; }
  }

  /* ---------------- telemetry ---------------- */
  function cdChipsHTML(obj) {
    if (!obj || typeof obj !== 'object') return '<div class="cd-chip none"><span class="k">技能</span><span class="v">--</span></div>';
    const keys = CD_ORDER.filter(function (k) { return Object.prototype.hasOwnProperty.call(obj, k); });
    if (!keys.length) return '<div class="cd-chip none"><span class="k">技能</span><span class="v">--</span></div>';
    let html = '';
    keys.forEach(function (k) {
      const arr = obj[k];
      const label = CD_LABELS[k] || k;
      if (!Array.isArray(arr) || arr.length < 3) {
        html += '<div class="cd-chip none" title="' + esc(label) + '"><span class="k">' + esc(label) + '</span><span class="v">--</span></div>';
        return;
      }
      const left = Math.max(0, Number(arr[0]) || 0);
      const total = Math.max(0, Number(arr[1]) || 0);
      const ready = !!Number(arr[2]) && left <= 0;
      let cls, val, p;
      if (ready) { cls = 'ready'; val = '就绪'; p = 0; }
      else if (left > 0) { cls = 'cool'; val = (left / 30).toFixed(1) + 's'; p = total > 0 ? clamp(left / total * 100, 0, 100) : 0; }
      else { cls = 'cool'; val = '冷却'; p = 0; }
      html += '<div class="cd-chip ' + cls + '" style="--p:' + p.toFixed(0) + '%" title="' + esc(label + ' 剩余 ' + left + ' / 总 ' + total) + '"><span class="k">' + esc(label) + '</span><span class="v">' + val + '</span></div>';
    });
    return html;
  }
  function renderTelemetry(o) {
    const t = o.telemetry;
    const empty = $('telEmpty'), body = $('telBody');
    if (!empty || !body) return;
    if (!t) {
      empty.hidden = false; body.hidden = true;
      setText($('telFile'), '等待遥测数据');
      return;
    }
    empty.hidden = true; body.hidden = false;
    setText($('telFile'), t.file || '—');
    const tag = $('telTag');
    if (tag) {
      tag.className = 'badge ' + (t.source === 'active' ? 'live' : 'quiet');
      const d = tag.querySelector('.dot'); if (d) d.className = 'dot ' + (t.source === 'active' ? 'hot' : '');
      const sp = tag.querySelector('span'); if (sp) sp.textContent = t.source === 'active' ? '实时' : '最新对局';
    }
    let names = ['我方', '对手'];
    const row = (o.recent || []).find(function (r) { return r.file === t.file; });
    if (t.ninja_name) {
      if (Array.isArray(t.ninja_name)) { names[0] = t.ninja_name[0] || names[0]; names[1] = t.ninja_name[1] || names[1]; }
      else if (typeof t.ninja_name === 'object') { names[0] = t.ninja_name.self || names[0]; names[1] = t.ninja_name.opp || names[1]; }
      else if (typeof t.ninja_name === 'string') { const p = t.ninja_name.split(' vs '); if (p[0]) names[0] = p[0]; if (p[1]) names[1] = p[1]; }
    } else if (row && row.ninja_name) {
      const parts = String(row.ninja_name).split(' vs ');
      if (parts[0]) names[0] = parts[0];
      if (parts[1]) names[1] = parts[1];
    }
    setText($('telSelfName'), names[0]);
    setText($('telOppName'), names[1]);
    const hpr = t.hpr || t.hp_pct || [];
    const pct100 = function (v) { v = Number(v) || 0; if (v > 0 && v <= 1) v *= 100; return clamp(v, 0, 100); };
    let ps = 0, po = 0;
    // 实时血量显示已关闭（HUD 抓屏太卡）；只有两侧都来自实时 HP 表才显示数值，
    // 否则显示 —，避免 tss 满血快照被当成实时血量。
    let hpShow = true;
    if (Array.isArray(t.hpsrc) && t.hpsrc.length >= 2 && !t.hpsrc.every(function (x) { return x === "table"; })) hpShow = false;
    if (Array.isArray(hpr) && hpr.length >= 2) { ps = pct100(hpr[0]); po = pct100(hpr[1]); }
    else if (t.hp_self_pct !== undefined) { ps = pct100(t.hp_self_pct); po = pct100(t.hp_opp_pct); }
    else if (Array.isArray(t.hp) && t.hp.length >= 2) {
      const hm = t.hmax || [100, 100];
      ps = hm[0] ? clamp(t.hp[0] / hm[0] * 100, 0, 100) : 0;
      po = hm[1] ? clamp(t.hp[1] / hm[1] * 100, 0, 100) : 0;
    }
    if (!hpShow) { ps = 0; po = 0; }
    setText($('telSelfPct'), hpShow ? Math.round(ps) + '%' : '—');
    setText($('telOppPct'), hpShow ? Math.round(po) + '%' : '—');
    const sb = $('telSelfBar'), ob = $('telOppBar');
    if (sb) sb.style.width = ps + '%';
    if (ob) ob.style.width = po + '%';
    setText($('telDist'), t.dist !== undefined && t.dist !== null ? Number(t.dist).toFixed(2) : '--');
    setText($('telRd'), t.rd !== undefined && t.rd !== null ? t.rd : '--');
    let ageTxt = '--';
    if (t.age !== undefined && t.age !== null) {
      const ag = Math.max(0, Number(t.age) || 0);
      ageTxt = ag >= 3600 ? (ag / 3600).toFixed(1) + ' 小时前' : (ag >= 120 ? (ag / 60).toFixed(1) + ' 分前' : ag.toFixed(1) + 's');
    }
    setText($('telAge'), ageTxt);
    const sSelf = $('cdSelf'), sOpp = $('cdOpp');
    if (sSelf) {
      const sig = 's:' + JSON.stringify(t.cds || null);
      if (sSelf.__sig !== sig) { sSelf.__sig = sig; sSelf.innerHTML = cdChipsHTML(t.cds); }
    }
    if (sOpp) {
      const sig = 'o:' + JSON.stringify(t.cdo || null);
      if (sOpp.__sig !== sig) { sOpp.__sig = sig; sOpp.innerHTML = cdChipsHTML(t.cdo); }
    }
  }

  /* ---------------- dataset / recent ---------------- */
  function renderDataset(o) {
    const ds = o.dataset, job = o.job || {}, running = !!job.running;
    const samples = ds && !ds.error ? ds.samples : null;
    setText($('dsSamples'), samples === null ? '--' : num(samples));
    setText($('dsGroups'), ds && ds.groups !== undefined ? num(ds.groups) : '--');
    setText($('dsMajority'), ds && ds.majority !== undefined ? (Number(ds.majority) * 100).toFixed(1) + '%' : '--');
    setText($('dsMtime'), ds && ds.mtime ? ('更新于 ' + ds.mtime + (ds.stale ? ' · 有新素材 ' + (ds.new_sessions || 0) + ' 局' : '')) : '尚未构建数据集');
    setText($('trainSamples'), samples === null ? '--' : num(samples));
    setText($('trainGroups'), ds && ds.groups !== undefined ? num(ds.groups) : '--');
    setText($('trainDim'), ds && ds.in_dim !== undefined && ds.in_dim !== null ? ds.in_dim + ' 维' : '--');
    setText($('trainMajority'), ds && ds.majority !== undefined ? (Number(ds.majority) * 100).toFixed(1) + '%' : '--');
    setText($('trainFile'), ds && ds.file ? ds.file : 'data/ui_live35.npz（尚未构建）');
    const stale = !!(ds && ds.stale && !ds.error);
    const sp = $('trainStalePill');
    if (sp) { sp.style.display = stale ? '' : 'none'; sp.textContent = stale ? ('有新素材 ' + (ds.new_sessions || 0) + ' 局') : '有新素材'; }
    const sh = $('trainStaleHint');
    if (sh) {
      sh.style.display = stale ? '' : 'none';
      const small = sh.querySelector('small');
      if (small) small.textContent = stale ? ((ds.latest_live || '') + ' · 开始训练会自动先重建') : '';
    }
    setText($('trainEpochsVal'), $('trainEpochs') ? $('trainEpochs').value : '45');
    const distEl = $('actionDist');
    if (distEl) {
      const dif = ds && ds.action_counts && ds.action_counts.length ? ds.action_counts : null;
      const sig = dif ? dif.join(',') : 'none';
      if (distEl.__sig !== sig) {
        distEl.__sig = sig;
        if (!dif) distEl.innerHTML = '<div class="empty small" style="grid-column:1/-1">构建训练集后显示动作分布。</div>';
        else {
          const total = dif.reduce(function (a, b) { return a + (Number(b) || 0); }, 0) || 1;
          let max = 1; dif.forEach(function (v) { if (Number(v) > max) max = Number(v); });
          let html = '';
          dif.forEach(function (v, i) {
            const p = (Number(v) || 0) / total * 100;
            const w = (Number(v) || 0) / max * 100;
            const nm = (ds.action_names && ds.action_names[i]) || ACTION_NAME[i] || String(i);
            const cn = ACTION_CN[i] || nm;
            html += '<div class="ad-row" title="' + esc(nm + ' · ' + num(v) + ' 拍') + '"><span class="ad-name">' + esc(cn) + '</span><span class="ad-track"><span class="ad-fill" style="width:' + w.toFixed(1) + '%"></span></span><span class="ad-val">' + p.toFixed(1) + '%</span></div>';
          });
          distEl.innerHTML = html;
        }
      }
    }
    ['btnBuildHome', 'btnGamesBuild', 'btnBuildDataset'].forEach(function (id) { const b = $(id); if (b) b.disabled = running; });
    const st = $('trainEpochs'); if (st) st.disabled = running;
    const btnTrain = $('btnStartTrain');
    if (btnTrain) {
      btnTrain.disabled = running || !ds || ds.error || !samples && !stale;
      btnTrain.title = stale ? '检测到新素材，将自动先重建训练集再训练' : '';
    }
  }

  function renderRecent(o) {
    const list = $('homeRecentList');
    if (!list) return;
    const rows = (o.recent || []).slice().sort(function (a, b) { return String(b.file).localeCompare(String(a.file)); }).slice(0, 5);
    const sig = rows.map(function (r) { return r.file + ':' + r.status + ':' + (r.ninja_name || '') + ':' + (r.rows || ''); }).join('|');
    if (list.__sig === sig) return;
    list.__sig = sig;
    if (!rows.length) { list.innerHTML = '<div class="mini-empty">还没有录制的对局。</div>'; return; }
    let html = '';
    rows.forEach(function (r) {
      const dot = r.status === 'recording' ? 'hot' : r.status === 'discarded' ? 'off' : 'on';
      html += '<button class="mini-game" data-file="' + esc(r.file) + '"><i class="dot ' + dot + '"></i><span class="mini-main"><b>' + esc(r.ninja_name || r.file) + '</b><small>' + esc(r.start || r.file) + '</small></span><span class="mini-side">' + esc(fmtDur(r.secs)) + '<small>' + esc(r.rows !== null && r.rows !== undefined ? num(r.rows) + ' 拍' : '') + '</small></span></button>';
    });
    list.innerHTML = html;
  }

  /* ---------------- highlight harvest ---------------- */
  function renderHarvest(o) {
    const h = o.harvest || {}, s = o.settings || {};
    if (!$('hvScanned')) return;
    const running = !!h.running;
    setText($('hvScanned'), num(h.scanned || 0));
    setText($('hvEligible'), num(h.eligible || 0));
    setText($('hvDone'), num(h.done || 0));
    setText($('hvSkipped'), num(h.skipped_low || 0));
    const pill = $('hvPill');
    if (pill) {
      let cls = '', txt = '待命';
      if (running && h.stop_requested) { cls = 'warn'; txt = '收尾中'; }
      else if (running) { cls = 'hot'; txt = '采集中'; }
      else if (h.state === 'done') { cls = 'good'; txt = '已完成'; }
      else if (h.state === 'error') { cls = 'bad'; txt = '出错'; }
      else if (h.state === 'stopped') { cls = 'warn'; txt = '已停止'; }
      if (pill.__cls !== cls || pill.textContent !== txt) { pill.__cls = cls; pill.className = 'pill ' + cls; pill.textContent = txt; }
    }
    const inp = $('hvMinViews');
    if (inp && document.activeElement !== inp) inp.value = s.harvest_min_views !== undefined ? s.harvest_min_views : (h.min_views !== undefined ? h.min_views : 30);
    const cur = h.current;
    let ct = '—';
    if (cur) {
      ct = '#' + (cur.id !== undefined ? cur.id : '?') + ' · 观看 ' + (cur.views !== undefined && cur.views !== null ? cur.views : '?') + ' · ' + (cur.stage === 'watching' ? ('录制 ' + shortSession(cur.session || '')) : '准备播放');
    }
    setText($('hvCurrent'), ct);
    let last = h.last || '';
    if (running && h.stop_requested) last = '已请求停止，等待当前回放结束… ' + last;
    setText($('hvLast'), last || '等待启动：请先把游戏停在“精彩战报”列表或段位赛页面。');
    const bs = $('btnHarvestStart'), bp = $('btnHarvestStop');
    if (bs) bs.disabled = running;
    if (bp) bp.disabled = !running || !!h.stop_requested;
  }

  /* ---------------- knowledge ---------------- */
  function kbCatLabel(c) { return ({ ninja: '忍者', scroll: '密卷', summon: '通灵', general: '通用操作' })[c] || '通用操作'; }
  function kbCatOptions(cur) {
    const cats = [['ninja', '忍者'], ['scroll', '密卷'], ['summon', '通灵'], ['general', '通用操作']];
    return cats.map(function (x) { return '<option value="' + x[0] + '"' + (x[0] === cur ? ' selected' : '') + '>' + x[1] + '</option>'; }).join('');
  }
  function renderKnowledgeSummary(sum) {
    sum = sum || {};
    const c = sum.counts || {};
    setText($('kbNinja'), String(c.ninja || 0));
    setText($('kbScroll'), String(c.scroll || 0));
    setText($('kbSummon'), String(c.summon || 0));
    setText($('kbGeneral'), String(c.general || 0));
    const act = sum.active !== undefined ? sum.active : (sum.count || 0);
    const pend = sum.pending || 0, rej = sum.rejected || 0;
    setText($('kbMeta'), '已加载 ' + (sum.count || 0) + ' 条 · 启用 ' + act + ' 条 · 待审批 ' + pend + ' 条' + (rej ? (' · 已拒绝 ' + rej + ' 条') : ''));
    setText($('kbPendingBadge'), '待审批 ' + pend);
    setText($('kbEngine'), '在线提示规则 ' + (sum.rules || 0) + ' 条');
  }
  function renderKnowledgeExtract(ex) {
    ex = ex || {};
    const last = (!ex.running && ex.last) ? ex.last : ex;
    const run = !!ex.running;
    const badge = $('kbExtractBadge');
    if (badge) {
      badge.className = 'badge ' + (run ? 'warn' : (ex.phase === 'error' ? 'bad' : 'quiet'));
      const dot = badge.querySelector('.dot'); if (dot) dot.className = 'dot' + (run ? ' warn' : '');
      const sp = badge.querySelector('span'); if (sp) sp.textContent = run ? '正在提取' : (ex.phase === 'error' ? '异常' : ((ex.phase === 'done' || last.message) ? '已完成' : '待命'));
    }
    const btn = $('btnKbExtract');
    if (btn) { btn.disabled = run; btn.classList.toggle('busy', run); }
    const info = run ? ((ex.message || '正在分析对局素材…') + (ex.current ? (' · ' + ex.current) : '')) : (last.message || '训练结束后会自动从新采集的对局提取候选知识；也可点「立即提取」。');
    setText($('kbExtractInfo'), info);
    const parts = [];
    if (run) parts.push('处理进度 ' + (ex.groups_done || 0) + ' / ' + (ex.groups_total || '?') + ' 组');
    else if (last.groups_total) parts.push('上次处理 ' + (last.groups_done || 0) + ' / ' + (last.groups_total) + ' 组');
    parts.push('待审批 ' + (((S.kb.data || {}).summary || {}).pending || 0));
    parts.push('本次新增 ' + (last.added || 0));
    parts.push('重复跳过 ' + (last.duplicates || 0));
    if (last.time) parts.push(last.time);
    setText($('kbExtractCounts'), parts.join(' · '));
  }
  function renderKnowledge(o) {
    if (!o || !o.knowledge) return;
    renderKnowledgeSummary(o.knowledge);
    const ex = o.knowledge_extract || {};
    renderKnowledgeExtract(ex);
    if (ex.running) S.kb.extractWasRunning = true;
    else if (S.kb.extractWasRunning) {
      S.kb.extractWasRunning = false;
      if (S.page === 'knowledge') loadKnowledge();
    }
  }
  function renderKnowledgePayload(p) {
    S.kb.loaded = true; S.kb.data = p || {};
    renderKnowledgeSummary((p && p.summary) || {});
    renderKnowledgeExtract(p && p.extract);
    const model = (p && p.model) || 'workbuddy/deepseek-v4.1-flash';
    setText($('kbTopTag'), model);
    const hint = $('kbHint');
    if (hint) hint.textContent = '分类模型：' + model + (p && p.gateway ? ' · 本地网关在线' : ' · 网关离线，将使用关键词兜底');
    renderKbList();
  }
  let kbLoading = false;
  async function loadKnowledge() {
    if (kbLoading) return;
    kbLoading = true;
    try { renderKnowledgePayload(await api('/api/knowledge')); }
    catch (e) { if (S.page === 'knowledge') toast(e.message || String(e), 'err'); }
    finally { kbLoading = false; }
  }
  function renderKbList() {
    const list = $('kbList'); if (!list) return;
    const es = ((S.kb.data || {}).entries) || [];
    setText($('kbCountBadge'), es.length + ' 条');
    if (!es.length) { list.innerHTML = '<div class="kb-empty">还没有补充知识。在上面写一条忍者/密卷/通灵/通用操作经验，提交后会自动归类并注入 AI。</div>'; return; }
    const ed = S.kb.editing;
    let html = '';
    es.forEach(function (e) {
      const id = esc(e.id || ''); const cat = e.category || 'general';
      if (ed && ed.id === e.id) {
        html += '<div class="kb-item editing" data-id="' + id + '">' +
          '<div class="kb-editgrid">' +
            '<label class="kb-field kb-field-wide"><span>知识内容</span><textarea class="kb-textarea kb-edit-area" data-kb-field="text">' + esc(ed.text || '') + '</textarea></label>' +
            '<label class="kb-field"><span>分类</span><select class="input kb-select" data-kb-field="category">' + kbCatOptions(ed.category) + '</select></label>' +
            '<label class="kb-field"><span>主题（忍者/密卷/通灵名或主题）</span><input class="input" data-kb-field="subject" value="' + esc(ed.subject || '') + '"></label>' +
            '<label class="kb-field kb-field-wide"><span>摘要</span><input class="input" data-kb-field="summary" value="' + esc(ed.summary || '') + '"></label>' +
            '<label class="kb-field kb-field-wide"><span>标签（逗号分隔）</span><input class="input" data-kb-field="tags" value="' + esc(ed.tags || '') + '"></label>' +
          '</div>' +
          '<div class="kb-item-actions"><button class="btn xs" data-kb-save><svg class="ic"><use href="#i-check"/></svg><span>保存修改</span></button><button class="btn xs ghost" data-kb-cancel>取消</button></div>' +
        '</div>';
        return;
      }
      const status = e.status || (e.enabled === false ? 'disabled' : 'active');
      const pending = status === 'pending';
      const rejected = status === 'rejected';
      const enabled = status === 'active';
      const tags = (e.tags || []).map(function (t) { return '<span class="kb-tag">' + esc(t) + '</span>'; }).join('');
      const conf = Number(e.confidence);
      const meta = [e.source === 'auto_extract' ? '自动提取' : (e.source === 'manual' ? '人工补充' : ''), e.classifier_model || '', isFinite(conf) ? ('置信 ' + Math.round(conf * 100) + '%') : '', e.classifier_fallback ? '关键词兜底' : '', e.updated_at || ''].filter(Boolean).join(' · ');
      const statusBadge = pending ? '<span class="kb-status st-pending">待审批</span>' : (rejected ? '<span class="kb-status st-rejected">已拒绝</span>' : (enabled ? '' : '<span class="kb-status st-disabled">已停用</span>'));
      const toggle = (pending || rejected) ? '' : '<label class="kb-toggle" title="停用后不参与 AI 提示"><input type="checkbox" data-kb-enable ' + (enabled ? 'checked' : '') + '><span>' + (enabled ? '启用' : '停用') + '</span></label>';
      const actions = [];
      if (pending || rejected) actions.push('<button class="btn xs" data-kb-approve><svg class="ic"><use href="#i-check"/></svg><span>' + (rejected ? '恢复通过' : '通过并启用') + '</span></button>');
      if (pending) actions.push('<button class="btn xs ghost" data-kb-reject>拒绝</button>');
      actions.push('<button class="btn xs ghost" data-kb-edit><svg class="ic"><use href="#i-edit"/></svg><span>修改</span></button>');
      actions.push('<button class="btn xs ghost" data-kb-reclass><svg class="ic"><use href="#i-chip"/></svg><span>重新分类</span></button>');
      actions.push('<button class="btn xs ghost danger" data-kb-delete>删除</button>');
      html += '<div class="kb-item ' + (pending ? 'pending ' : '') + (rejected ? 'rejected ' : '') + (enabled || pending ? '' : 'off') + '" data-id="' + id + '">' +
        '<div class="kb-item-head">' +
          '<span class="kb-cat cat-' + esc(cat) + '">' + kbCatLabel(cat) + '</span>' +
          '<b class="kb-subject">' + esc(e.subject || '未指定主题') + '</b>' +
          statusBadge +
          '<span class="kb-item-summary">' + esc(e.summary || '') + '</span>' +
          toggle +
        '</div>' +
        '<div class="kb-item-text">' + esc(e.text || '') + '</div>' +
        '<div class="kb-item-meta">' + esc(meta) + (tags ? '<span class="kb-tags">' + tags + '</span>' : '') + '</div>' +
        '<div class="kb-item-actions">' + actions.join('') + '</div>' +
      '</div>';
    });
    list.innerHTML = html;
  }
  async function kbAdd(btn) {
    const inp = $('kbInput'); const text = inp ? inp.value.trim() : '';
    if (!text) { toast('先写一条知识内容', 'warn'); return; }
    const cat = $('kbCategory') ? $('kbCategory').value : 'auto';
    await withBtn(btn, async function () {
      const r = await api('/api/knowledge/add', { body: { text: text, category: cat } });
      if (r.knowledge) renderKnowledgePayload(r.knowledge);
      if (inp) inp.value = '';
      toast('已归类为「' + kbCatLabel((r.entry || {}).category) + '」并加入知识库', 'ok');
      await refresh(true);
    });
  }
  async function kbPatch(btn, id, patch, okMsg, after) {
    await withBtn(btn, async function () {
      const r = await api('/api/knowledge/update', { body: Object.assign({ id: id }, patch) });
      if (r.knowledge) renderKnowledgePayload(r.knowledge);
      if (after) { after(); renderKbList(); }
      toast(okMsg || '已保存', 'ok');
      await refresh(true);
    });
  }
  function kbDelete(btn, id) {
    if (btn.dataset.confirm !== '1') {
      btn.dataset.confirm = '1'; btn.textContent = '确认删除？';
      setTimeout(function () { if (btn.isConnected) { btn.dataset.confirm = '0'; btn.textContent = '删除'; } }, 3200);
      return;
    }
    withBtn(btn, async function () {
      const r = await api('/api/knowledge/delete', { body: { id: id } });
      if (r.knowledge) renderKnowledgePayload(r.knowledge);
      if (S.kb.editing && S.kb.editing.id === id) S.kb.editing = null;
      toast('已删除知识条目', 'ok');
      await refresh(true);
    });
  }

  async function kbApprove(btn, id) {
    await withBtn(btn, async function () {
      const r = await api('/api/knowledge/approve', { body: { id: id } });
      if (r.knowledge) renderKnowledgePayload(r.knowledge);
      toast('已通过，条目将参与 AI 在线提示', 'ok');
      await refresh(true);
    });
  }
  async function kbReject(btn, id) {
    await withBtn(btn, async function () {
      const r = await api('/api/knowledge/reject', { body: { id: id } });
      if (r.knowledge) renderKnowledgePayload(r.knowledge);
      toast('已拒绝该条知识', 'ok');
      await refresh(true);
    });
  }
  async function kbExtract(btn) {
    await withBtn(btn, async function () {
      const r = await api('/api/knowledge/extract', { body: { max_sessions: 8, max_groups: 6 } });
      if (r.already) toast('已有提取任务在运行，等待完成', 'warn');
      else toast('已开始从最近对局自动提取知识', 'ok');
      const ex = r.extract || {};
      renderKnowledgeExtract(ex);
      S.kb.extractWasRunning = true;
      await refresh(true);
    });
  }

  /* ---------------- games ---------------- */
  function gameStatus(r) {
    if (r.status === 'recording') return { cls: 'rec', label: '录制中', dot: 'hot' };
    if (r.status === 'discarded') return { cls: 'discarded', label: '已丢弃', dot: 'off' };
    return { cls: 'done', label: '可训练', dot: 'on' };
  }
  function filteredGames(o) {
    const g = S.games;
    let rows = (o.recent || []).slice().sort(function (a, b) { return String(b.file).localeCompare(String(a.file)); });
    if (g.filter === 'done') rows = rows.filter(function (r) { return r.status === 'done'; });
    else if (g.filter === 'recording') rows = rows.filter(function (r) { return r.status === 'recording'; });
    else if (g.filter === 'discarded') rows = rows.filter(function (r) { return r.status === 'discarded'; });
    const q = (g.search || '').trim().toLowerCase();
    if (q) rows = rows.filter(function (r) { return String(r.file).toLowerCase().indexOf(q) >= 0 || String(r.ninja_name || '').toLowerCase().indexOf(q) >= 0 || String(r.start || '').toLowerCase().indexOf(q) >= 0; });
    return rows;
  }
  function renderGames(o) {
    const list = $('gamesList');
    if (!list) return;
    const all = (o.recent || []);
    const present = new Set(all.map(function (r) { return r.file; }));
    S.games.selected.forEach(function (f) { if (!present.has(f)) S.games.selected.delete(f); });
    const rows = filteredGames(o);
    const total = all.length;
    const done = all.filter(function (r) { return r.status === 'done'; }).length;
    const rec = all.filter(function (r) { return r.status === 'recording'; }).length;
    const disc = all.filter(function (r) { return r.status === 'discarded'; }).length;
    setText($('gameCount'), '共 ' + total + ' 局 · 可训练 ' + done + ' · 录制中 ' + rec + ' · 已丢弃 ' + disc);
    const empty = $('gamesEmpty');
    if (empty) empty.hidden = rows.length > 0;
    let sig = rows.map(function (r) {
      return [r.file, r.status, r.discarded ? 1 : 0, r.rows, r.secs, r.hz, r.size_kb, r.ninja_name || '', S.games.selected.has(r.file) ? 1 : 0].join('~');
    }).join('|');
    if (list.__sig === sig) { renderBatch(o); updateActiveGameRow(rows); return; }
    list.__sig = sig;
    if (!rows.length) { list.innerHTML = ''; renderBatch(o); return; }
    let html = '';
    rows.forEach(function (r) {
      const st = gameStatus(r);
      const sel = S.games.selected.has(r.file);
      html += '<div class="game-row ' + (sel ? 'sel ' : '') + (r.status === 'discarded' ? 'discarded' : '') + '" data-file="' + esc(r.file) + '">' +
        '<input type="checkbox" class="row-check" data-file="' + esc(r.file) + '" ' + (sel ? 'checked' : '') + '>' +
        '<span class="g-time">' + esc(shortTime(r.start)) + '</span>' +
        '<span class="g-ninja"><b>' + esc(r.ninja_name || '未知对位') + '</b><small>' + esc(r.file) + '</small></span>' +
        '<span class="g-num g-rows">' + esc(r.rows !== null && r.rows !== undefined ? num(r.rows) : '--') + '</span>' +
        '<span class="g-num g-secs">' + esc(fmtDur(r.secs)) + '</span>' +
        '<span class="g-num g-hz">' + esc(r.hz ? Number(r.hz).toFixed(1) + 'Hz' : '--') + '</span>' +
        '<span class="g-num g-size">' + esc(r.size_kb !== null && r.size_kb !== undefined ? r.size_kb + ' KB' : '--') + '</span>' +
        '<span class="g-status ' + st.cls + '"><i class="dot ' + st.dot + '"></i>' + st.label + '</span>' +
        '<span class="g-act">' +
          (r.status === 'discarded' ? '<button class="btn xs ghost" data-act="restore" data-file="' + esc(r.file) + '">恢复</button>' : (r.status === 'recording' ? '<span class="tag">录制中</span>' : '<button class="btn xs ghost" data-act="discard" data-file="' + esc(r.file) + '">丢弃</button>')) +
          '<button class="icon-btn" style="width:26px;height:26px" data-detail="' + esc(r.file) + '" title="详情"><svg class="ic"><use href="#i-chev"/></svg></button>' +
        '</span></div>';
    });
    list.innerHTML = html;
    renderBatch(o);
  }
  function updateActiveGameRow(rows) {
    rows.forEach(function (r) {
      if (r.status !== 'recording') return;
      const el = $('gamesList') ? $('gamesList').querySelector('.game-row[data-file="' + String(r.file).replace(/"/g, '\\"') + '"]') : null;
      if (!el) return;
      const a = el.querySelector('.g-rows'), b = el.querySelector('.g-secs');
      if (a) a.textContent = r.rows !== null && r.rows !== undefined ? num(r.rows) : '--';
      if (b) b.textContent = fmtDur(r.secs);
    });
  }
  function renderBatch(o) {
    const sel = Array.from(S.games.selected);
    const rows = (o.recent || []).filter(function (r) { return S.games.selected.has(r.file); });
    const canDiscard = rows.filter(function (r) { return r.status === 'done'; }).length;
    const canRestore = rows.filter(function (r) { return r.status === 'discarded'; }).length;
    setText($('gameSelCount'), '已选 ' + sel.length);
    const bar = $('batchBar');
    if (bar) bar.classList.toggle('show', sel.length > 0);
    setText($('batchText'), '已选 ' + sel.length + ' 项' + (canDiscard ? ' · 可丢弃 ' + canDiscard : '') + (canRestore ? ' · 可恢复 ' + canRestore : ''));
    const bd = $('batchDiscard'), br = $('batchRestore');
    if (bd) bd.disabled = !canDiscard;
    if (br) br.disabled = !canRestore;
  }
  async function gameAction(files, act) {
    if (!files || !files.length) { toast('没有可操作的对局', 'warn'); return; }
    try {
      const r = await api('/api/games/' + act, { body: { files: files } });
      const n = r.done ? r.done.length : files.length;
      if (r.errors && r.errors.length) toast((r.msg || (act === 'discard' ? '丢弃' : '恢复') + '完成 ' + n + ' 项，但有 ' + r.errors.length + ' 项失败：' + r.errors[0]), 'warn');
      else toast((act === 'discard' ? '已丢弃 ' : '已恢复 ') + n + ' 局', 'ok');
      files.forEach(function (f) { S.games.selected.delete(f); });
      await refresh(true);
    } catch (e) { toast(e.message || String(e), 'err'); }
  }

  /* ---------------- drawer ---------------- */
  function showDrawer(file) {
    const o = S.overview; if (!o) return;
    const row = (o.recent || []).find(function (r) { return r.file === file; });
    S.games.drawer = file;
    const root = $('drawer');
    if (!root) return;
    populateDrawer(row, file);
    root.hidden = false;
    requestAnimationFrame(function () { root.classList.add('show'); });
  }
  function hideDrawer() {
    const root = $('drawer'); if (!root) return;
    S.games.drawer = null;
    root.classList.remove('show');
    setTimeout(function () { if (!root.classList.contains('show')) root.hidden = true; }, 300);
  }
  function populateDrawer(row, file) {
    const title = $('drawerTitle'), body = $('drawerBody');
    if (!body) return;
    setText(title, row ? (row.ninja_name || row.file) : (file || '对局详情'));
    if (!row) { body.innerHTML = '<div class="empty">找不到这条对局记录（可能已被移动）。</div>'; return; }
    const st = gameStatus(row);
    const fields = [
      ['文件名', row.file], ['状态', st.label], ['开始时间', row.start || '--'], ['文件修改', row.mtime || '--'],
      ['忍者对位', row.ninja_name || '--'], ['忍者指纹', row.ninja_fp || '--'],
      ['拍数', row.rows !== null && row.rows !== undefined ? num(row.rows) : '--'], ['时长', fmtDur(row.secs)],
      ['频率', row.hz ? Number(row.hz).toFixed(2) + ' Hz' : '--'], ['大小', row.size_kb !== undefined ? row.size_kb + ' KB' : '--'],
      ['输入侧文件', row.input ? '存在' : '无'], ['丢弃时间', row.discarded_at || '--'], ['丢弃原因', row.reason || '--']
    ];
    let kv = '';
    fields.forEach(function (f) { kv += '<dt>' + esc(f[0]) + '</dt><dd>' + esc(f[1] === '' || f[1] === null || f[1] === undefined ? '--' : f[1]) + '</dd>'; });
    body.innerHTML = '<div class="d-section"><h3>概览</h3><dl class="d-kv">' + kv + '</dl></div>' +
      '<div class="d-section"><h3>操作</h3><div class="d-actions" style="border:0;padding:0;margin:0">' +
      (row.status === 'discarded' ? '<button class="btn sm" data-act="restore" data-file="' + esc(row.file) + '"><svg class="ic"><use href="#i-restore"/></svg>恢复到训练集</button>' : (row.status === 'recording' ? '<span class="tag">录制中，结束后可操作</span>' : '<button class="btn sm danger-ghost" data-act="discard" data-file="' + esc(row.file) + '"><svg class="ic"><use href="#i-trash"/></svg>丢弃这局</button>')) +
      '<button class="btn sm ghost" data-copy="' + esc(row.file) + '"><svg class="ic"><use href="#i-copy"/></svg>复制文件名</button>' +
      '<button class="btn sm ghost" data-open="live"><svg class="ic"><use href="#i-folder"/></svg>打开对局目录</button>' +
      '</div></div>';
  }
  async function copyText(text) {
    try { await navigator.clipboard.writeText(text); toast('已复制：' + text, 'ok'); }
    catch (e) {
      try { const ta = document.createElement('textarea'); ta.value = text; document.body.appendChild(ta); ta.select(); document.execCommand('copy'); ta.remove(); toast('已复制：' + text, 'ok'); }
      catch (e2) { toast('复制失败', 'err'); }
    }
  }

  /* ---------------- train / models ---------------- */
  function renderTrain(o) {
    const job = o.job || {};
    const running = !!job.running;
    const lines = Array.isArray(job.lines) ? job.lines : [];
    const pill = $('trainJobPill');
    if (pill) {
      let cls = '', txt = '空闲';
      if (running) { cls = 'hot'; txt = '运行中'; }
      else if (job.ok === true) { cls = 'good'; txt = '完成'; }
      else if (job.ok === false) { cls = 'warn'; txt = '失败'; }
      pill.className = 'pill ' + cls;
      setText(pill, txt);
    }
    const pf = $('trainProgress');
    if (pf) {
      pf.classList.toggle('running', running);
      pf.classList.toggle('ok', !running && job.ok === true);
      pf.classList.toggle('err', !running && job.ok === false);
      if (running) pf.style.width = '';
      else pf.style.width = job.ok === true ? '100%' : (job.ok === false ? '100%' : '0%');
    }
    const kind = job.kind === 'train' ? '训练' : (job.kind === 'dataset' ? '数据集构建' : '任务');
    let status = '尚无任务。';
    if (job.id) {
      status = kind + ' ' + (job.id || '') + ' · ' + (job.msg || '') + (job.started ? ' · 开始 ' + job.started : '') + (job.finished ? ' · 结束 ' + job.finished : '');
    }
    setText($('trainJobStatus'), status);
    const term = $('trainLog');
    if (term) {
      const shown = lines.slice(-140);
      const sig = shown.length + '#' + (shown[shown.length - 1] || '') + '#' + (running ? '1' : '0');
      if (term.__sig !== sig) {
        term.__sig = sig;
        if (!shown.length) term.innerHTML = '<span class="t-dim">暂无任务输出。</span>';
        else {
          let html = '';
          shown.forEach(function (ln) {
            const low = String(ln).toLowerCase();
            let cls = '';
            if (low.indexOf('error') >= 0 || low.indexOf('traceback') >= 0 || ln.indexOf('失败') >= 0 || low.indexOf('exception') >= 0) cls = 't-err';
            else if (low.indexOf('saved') >= 0 || ln.indexOf('完成') >= 0 || low.indexOf('ok') >= 0) cls = 't-ok';
            html += '<span class="' + cls + '">' + esc(ln) + '</span>\n';
          });
          term.innerHTML = html;
        }
        if (prefs.logFollow) term.scrollTop = term.scrollHeight;
      }
    }
  }
  function metaMetric(meta) {
    const m = meta || {};
    const keys = ['val_balacc', 'val_bal_acc', 'val_balance_acc', 'bal_acc', 'val_acc', 'acc'];
    for (let i = 0; i < keys.length; i++) {
      if (m[keys[i]] !== undefined && m[keys[i]] !== null && !isNaN(Number(m[keys[i]]))) return Number(m[keys[i]]);
    }
    return null;
  }
  function renderModels(o) {
    const box = $('modelList');
    if (!box) return;
    const all = o.models || [];
    const comp = all.filter(function (m) { return m.compatible; }).sort(function (a, b) { return String(b.mtime || '').localeCompare(String(a.mtime || '')); });
    const other = all.length - comp.length;
    setText($('modelCount'), comp.length + ' 个可用' + (other > 0 ? ' · ' + other + ' 个旧模型不兼容' : ''));
    const cur = (o.settings || {}).ai_model;
    const sig = comp.map(function (m) { return [m.rel, m.mtime, m.size_kb, cur === m.rel ? 1 : 0].join('~'); }).join('|') + '|' + other;
    if (box.__sig === sig) return;
    box.__sig = sig;
    if (!comp.length) { box.innerHTML = '<div class="empty" style="grid-column:1/-1">还没有兼容模型。先在左侧重建训练集并开始训练。</div>'; return; }
    let html = '';
    comp.forEach(function (m) {
      const meta = m.meta || {};
      const acc = metaMetric(meta);
      const isCur = m.rel === cur;
      const bits = [];
      bits.push('输入 <span>' + (m.in_dim !== undefined ? m.in_dim : '?') + '</span>');
      bits.push('类别 <span>' + (m.n_cls !== undefined ? m.n_cls : '?') + '</span>');
      if (m.hidden) bits.push('隐藏 <span>' + m.hidden + '</span>');
      if (meta.epochs !== undefined) bits.push('epochs <span>' + meta.epochs + '</span>');
      if (meta.samples !== undefined) bits.push('样本 <span>' + meta.samples + '</span>');
      html += '<div class="model-card ' + (isCur ? 'current' : '') + '">' +
        '<div class="model-top"><b title="' + esc(m.file) + '">' + esc(m.file || m.rel) + '</b>' + (isCur ? '<span class="tag ok">当前</span>' : '<span class="tag">' + (m.action_feat_dim > 0 ? '含动作历史' : (m.ninja_dim > 0 ? '含忍者身份' : '35 维')) + '</span>') + '</div>' +
        '<div class="model-meta">' + bits.join(' · ') + '<br>' + (acc !== null ? '验证指标 <span>' + (acc <= 1.5 ? (acc * 100).toFixed(1) + '%' : acc.toFixed(1) + '%') + '</span> · ' : '') + '<span>' + esc(m.mtime || '') + '</span> · <span>' + esc(m.size_kb) + ' KB</span></div>' +
        '<div class="model-actions"><span class="model-meta">' + esc(m.rel) + '</span>' +
        (isCur ? '<span class="tag ok">正在使用</span>' : '<button class="btn xs" data-use-model="' + esc(m.rel) + '" ' + ((o.processes || {}).ai && o.processes.ai.running ? 'disabled title="AI 运行中，先停止 AI"' : '') + '>设为当前</button>') +
        '</div></div>';
    });
    box.innerHTML = html;
  }

  /* ---------------- logs ---------------- */
  async function loadLogs() {
    try {
      const j = await api('/api/logs?n=250');
      S.logs.events = j.events || [];
      S.logs.job = j.job || null;
      S.logs.loaded = true;
      renderLogs();
    } catch (e) { /* offline banner handled by refresh */ }
  }
  function renderLogs() {
    const box = $('logBox');
    if (!box) return;
    const search = (S.logSearch || '').trim().toLowerCase();
    const follow = $('logFollow') ? $('logFollow').checked : true;
    let html = '', count = 0;
    if (S.logTab === 'events') {
      let ev = S.logs.events || [];
      if (search) ev = ev.filter(function (e) { return String(e.msg || '').toLowerCase().indexOf(search) >= 0; });
      count = ev.length;
      ev.forEach(function (e) {
        const lvl = e.level || 'info';
        html += '<div class="log-line ' + esc(lvl) + '"><span class="l-time">' + esc(e.t || '') + '</span><span class="l-lvl">' + esc(lvl) + '</span><span class="l-msg">' + esc(e.msg || '') + '</span></div>';
      });
      if (!count) html = '<div class="empty">暂无事件。</div>';
    } else {
      let lines = (S.logs.job && S.logs.job.lines) || [];
      if (search) lines = lines.filter(function (ln) { return String(ln).toLowerCase().indexOf(search) >= 0; });
      count = lines.length;
      lines.forEach(function (ln) { html += '<div class="log-jobline">' + esc(ln) + '</div>'; });
      if (!count) html = '<div class="empty">暂无任务输出。</div>';
    }
    setText($('logCount'), count + ' 条');
    const sig = S.logTab + '|' + search + '|' + count + '|' + html.length + '|' + html.slice(-80);
    if (box.__sig !== sig) {
      box.__sig = sig;
      const oldTop = box.scrollTop;
      box.innerHTML = html;
      if (follow) box.scrollTop = box.scrollHeight; else box.scrollTop = oldTop;
    } else if (follow) {
      const nearBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 120;
      if (nearBottom) box.scrollTop = box.scrollHeight;
    }
  }

  /* ---------------- settings ---------------- */
  let settingsSaveFlash = null;
  function markSaved() {
    const el = $('settingsSaved'); if (!el) return;
    el.textContent = '已保存 ' + new Date().toLocaleTimeString('zh-CN', { hour12: false });
    if (settingsSaveFlash) clearTimeout(settingsSaveFlash);
    settingsSaveFlash = setTimeout(function () { el.textContent = '已自动保存'; }, 1800);
  }
  async function saveSettings(patch, silent) {
    try {
      const r = await api('/api/settings', { body: patch });
      if (S.overview) S.overview.settings = r.settings || Object.assign({}, S.overview.settings, patch);
      markSaved();
      if (!silent) toast('设置已保存', 'ok');
      return r.settings;
    } catch (e) { toast('保存失败：' + (e.message || e), 'err'); throw e; }
  }
  function scheduleSettings(patch) {
    if (S.settingsTimer) clearTimeout(S.settingsTimer);
    S.settingsTimer = setTimeout(function () { saveSettings(patch, true).catch(function () {}); }, 380);
  }
  function renderSettings(o) {
    const s = o.settings || {};
    const seg = $('setAiMode');
    if (seg) qsa('button', seg).forEach(function (b) { b.classList.toggle('active', b.dataset.mode === (s.ai_mode || 'control')); });
    const gate = $('setGateCd'); if (gate && document.activeElement !== gate) gate.checked = !!s.ai_gate_cd;
    const aiIn = $('setAiInterval');
    if (aiIn && document.activeElement !== aiIn) { aiIn.value = s.ai_interval !== undefined ? s.ai_interval : 0.08; }
    if (aiIn) { updateRange(aiIn); setText($('setAiIntervalVal'), Number(aiIn.value).toFixed(2) + ' s'); }
    const hz = $('setHz');
    if (hz && document.activeElement !== hz) hz.value = s.hz !== undefined ? s.hz : 10;
    if (hz) { updateRange(hz); setText($('setHzVal'), hz.value + ' Hz'); }
    const ep = $('setEpochs');
    if (ep && document.activeElement !== ep) ep.value = s.train_epochs !== undefined ? s.train_epochs : 45;
    const trEp = $('trainEpochs');
    if (trEp && document.activeElement !== trEp && document.activeElement !== $('setEpochs')) trEp.value = s.train_epochs !== undefined ? s.train_epochs : 45;
    if (trEp) { updateRange(trEp); setText($('trainEpochsVal'), trEp.value); }
    const onTopRow = $('onTopRow'); if (onTopRow) onTopRow.style.display = S.desktop ? '' : 'none';
    applyPrefs();
  }

  /* ---------------- overview application ---------------- */
  function applyOverview(o) {
    S.overview = o;
    renderChrome(o);
    renderAI(o);
    renderTelemetry(o);
    renderDataset(o);
    renderRecent(o);
    renderHarvest(o);
    renderTrain(o);
    renderModels(o);
    renderGames(o);
    renderKnowledge(o);
    renderSettings(o);
    if (S.games.drawer) {
      const row = (o.recent || []).find(function (r) { return r.file === S.games.drawer; });
      populateDrawer(row, S.games.drawer);
    }
    if (S.page === 'logs') renderLogs();
    if (S.offline) { S.offline = false; toast('已重新连接控制台服务', 'ok'); }
  }
  async function refresh(force) {
    if (S.refreshing) return;
    S.refreshing = true;
    try {
      const o = await api('/api/overview');
      applyOverview(o);
      if (S.page === 'logs') loadLogs();
    } catch (e) {
      if (!S.offline) {
        S.offline = true;
        setText($('tbColText'), '控制台离线'); setText($('tbAiText'), '—');
        setDot($('tbColDot'), 'off'); setDot($('tbAiDot'), 'off');
      }
    } finally {
      S.refreshing = false;
      scheduleRefresh();
    }
  }
  function scheduleRefresh() {
    if (S.refreshTimer) clearTimeout(S.refreshTimer);
    const delay = document.hidden ? 9000 : (S.page === 'logs' ? 2600 : 1200);
    S.refreshTimer = setTimeout(function () { refresh(); }, delay);
  }

  /* ---------------- actions ---------------- */
  async function collectToggle(btn) {
    const o = S.overview; if (!o) return;
    const run = !!((o.processes || {}).collector || {}).running;
    await withBtn(btn, async function () {
      const r = await api(run ? '/api/collector/stop' : '/api/collector/start', { body: {} });
      toast(r.msg || (run ? '已请求停止采集' : '采集器已启动'), 'ok');
      await refresh(true);
    });
  }
  async function aiStart(btn) {
    const o = S.overview; if (!o) return;
    const comp = compatibleModels(o);
    if (!comp.length) { toast('没有可用的兼容模型，请先训练', 'warn'); return; }
    const model = $('aiModel') ? $('aiModel').value : (o.settings || {}).ai_model;
    const mode = (o.settings || {}).ai_mode || 'control';
    const gate = $('aiGateCd') ? $('aiGateCd').checked : true;
    await withBtn(btn, async function () {
      const r = await api('/api/ai/start', { body: { model: model, mode: mode, gate_cd: gate } });
      toast(r.msg || 'AI 已启动', 'ok');
      await refresh(true);
    });
  }
  async function aiStop(btn) {
    await withBtn(btn, async function () {
      const r = await api('/api/ai/stop', { body: {} });
      toast(r.msg || 'AI 已停止', 'ok');
      await refresh(true);
    });
  }
  async function hudToggle(btn, start) {
    await withBtn(btn, async function () {
      const r = await api(start ? '/api/hud/start' : '/api/hud/stop', { body: {} });
      toast(r.msg || (start ? '对手 CD 面板已启动' : '对手 CD 面板已关闭'), 'ok');
      await refresh(true);
    });
  }
  async function harvestStart(btn) {
    const inp = $('hvMinViews');
    let mv = inp ? parseInt(inp.value, 10) : 30;
    if (!isFinite(mv) || mv < 0) mv = 0;
    if (mv > 100000) mv = 100000;
    if (inp) inp.value = mv;
    await withBtn(btn, async function () {
      const r = await api('/api/harvest/start', { body: { min_views: mv } });
      toast(r.msg || '精彩战报采集已启动', 'ok');
      await refresh(true);
    });
  }
  async function harvestStop(btn) {
    await withBtn(btn, async function () {
      const r = await api('/api/harvest/stop', { body: {} });
      toast(r.msg || '已请求停止精彩战报采集', 'ok');
      await refresh(true);
    });
  }
  async function buildDataset(btn) {
    await withBtn(btn, async function () {
      const r = await api('/api/dataset/build', { body: {} });
      toast(r.msg || '数据集构建任务已开始', 'ok');
      if (S.page !== 'train') go('train');
      await refresh(true);
      loadLogs();
    });
  }
  async function startTrain(btn) {
    const ep = $('trainEpochs') ? Number($('trainEpochs').value) : 45;
    await withBtn(btn, async function () {
      const r = await api('/api/train/start', { body: { epochs: ep } });
      toast(r.msg || '训练任务已开始', 'ok');
      await refresh(true);
      loadLogs();
    });
  }
  async function openDir(target) {
    try { const r = await api('/api/open', { body: { target: target } }); toast(r.msg || '已打开目录', 'ok'); }
    catch (e) { toast(e.message || String(e), 'err'); }
  }

  /* ---------------- command palette ---------------- */
  function paletteCommands() {
    const o = S.overview || {};
    const procs = o.processes || {};
    const colRun = !!((procs.collector || {}).running);
    const aiRun = !!((procs.ai || {}).running);
    const hudRun = !!((procs.hud || {}).running);
    const cmds = [
      { name: '驾驶舱', sub: '页面', icon: 'home', run: function () { go('home'); } },
      { name: '对局库', sub: '页面', icon: 'folder', run: function () { go('games'); } },
      { name: '训练', sub: '页面', icon: 'train', run: function () { go('train'); } },
      { name: '日志', sub: '页面', icon: 'logs', run: function () { go('logs'); } },
      { name: '设置', sub: '页面', icon: 'settings', run: function () { go('settings'); } },
      { name: colRun ? '停止采集器' : '启动采集器', sub: '控制', icon: colRun ? 'stop' : 'play', run: function () { collectToggle(null).catch(function () {}); } },
      { name: aiRun ? '停止 AI' : '启动 AI', sub: '控制', icon: aiRun ? 'stop' : 'play', run: function () { if (aiRun) aiStop(null).catch(function () {}); else aiStart(null).catch(function () {}); } },
      { name: hudRun ? '关闭对手 CD 面板' : '启动对手 CD 面板', sub: '控制', icon: hudRun ? 'stop' : 'play', run: function () { hudToggle(null, !hudRun).catch(function () {}); } },
      { name: '重建训练集', sub: '任务', icon: 'db', run: function () { buildDataset(null).catch(function () {}); } },
      { name: '开始训练', sub: '任务', icon: 'train', run: function () { startTrain(null).catch(function () {}); } },
      { name: prefs.lowPower ? '关闭省电模式' : '开启省电模式', sub: '外观', icon: 'bolt', run: function () { prefs.lowPower = !prefs.lowPower; savePrefs(); applyPrefs(); renderPrefsOnly(); toast(prefs.lowPower ? '省电模式已开启' : '省电模式已关闭', 'ok'); } },
      { name: '打开项目目录', sub: '目录', icon: 'folder', run: function () { openDir('root'); } },
      { name: '立即刷新状态', sub: '系统', icon: 'refresh', run: function () { refresh(true); } }
    ];
    return cmds;
  }
  function renderPalette() {
    const inp = $('paletteInput'), list = $('paletteList');
    if (!list) return;
    const q = (inp ? inp.value : '').trim().toLowerCase();
    let items = paletteCommands();
    if (q) items = items.filter(function (c) { return (c.name + ' ' + (c.sub || '')).toLowerCase().indexOf(q) >= 0; });
    S.palette.items = items;
    if (S.palette.idx >= items.length) S.palette.idx = Math.max(0, items.length - 1);
    if (!items.length) { list.innerHTML = '<div class="empty">没有匹配的命令</div>'; return; }
    let html = '';
    items.forEach(function (c, i) {
      html += '<button class="p-item ' + (i === S.palette.idx ? 'active' : '') + '" data-idx="' + i + '"><svg class="ic"><use href="#i-' + esc(c.icon) + '"/></svg><span>' + esc(c.name) + '</span><span class="p-sub">' + esc(c.sub || '') + '</span></button>';
    });
    list.innerHTML = html;
    const act = list.querySelector('.p-item.active');
    if (act && act.scrollIntoView) act.scrollIntoView({ block: 'nearest' });
  }
  function openPalette() {
    const root = $('palette'); if (!root) return;
    S.palette.open = true; S.palette.idx = 0;
    const inp = $('paletteInput'); if (inp) inp.value = '';
    renderPalette();
    root.hidden = false;
    requestAnimationFrame(function () { root.classList.add('show'); if (inp) inp.focus(); });
  }
  function closePalette() {
    const root = $('palette'); if (!root) return;
    S.palette.open = false;
    root.classList.remove('show');
    setTimeout(function () { if (!S.palette.open) root.hidden = true; }, 220);
  }
  function runPalette(idx) {
    const c = S.palette.items[idx];
    if (!c) return;
    closePalette();
    try { c.run(); } catch (e) { toast(e.message || String(e), 'err'); }
  }
  async function toggleLowPowerFromPref() {
    prefs.lowPower = !prefs.lowPower; savePrefs(); applyPrefs();
    if (S.overview) renderSettings(S.overview);
    toast(prefs.lowPower ? '已开启省电模式' : '已关闭省电模式', 'ok');
  }
  function renderPrefsOnly() {
    applyPrefs();
  }

  /* ---------------- event bindings ---------------- */
  function bind() {
    qsa('.nav-item').forEach(function (b) { b.addEventListener('click', function () { go(b.dataset.page); }); });
    $('tbCmd').addEventListener('click', openPalette);
    $('btnPalette').addEventListener('click', openPalette);
    $('sideOpenRoot').addEventListener('click', function () { openDir('root'); });
    $('btnHomeRoot').addEventListener('click', function () { openDir('root'); });
    $('winMin').addEventListener('click', function () { pyApi('minimize'); });
    $('winMax').addEventListener('click', function () { pyApi('toggle_maximize'); });
    $('winClose').addEventListener('click', function () { pyApi('close'); });

    $('btnHomeCollect').addEventListener('click', function () { collectToggle(this); });
    $('btnAiStart').addEventListener('click', function () { aiStart(this); });
    $('btnAiStop').addEventListener('click', function () { aiStop(this); });
    $('btnHudStart').addEventListener('click', function () { hudToggle(this, true); });
    $('btnHudStop').addEventListener('click', function () { hudToggle(this, false); });
    $('btnHarvestStart').addEventListener('click', function () { harvestStart(this); });
    $('btnHomeHarvest').addEventListener('click', function () { harvestStart(this); });
    $('btnHarvestStop').addEventListener('click', function () { harvestStop(this); });
    $('hvMinViews').addEventListener('change', function () {
      let v = parseInt(this.value, 10); if (!isFinite(v) || v < 0) v = 0; if (v > 100000) v = 100000;
      this.value = v;
      saveSettings({ harvest_min_views: v }, true).then(function () { refresh(true); }).catch(function () {});
    });
    $('btnBuildHome').addEventListener('click', function () { buildDataset(this); });
    $('btnGoTrain').addEventListener('click', function () { go('train'); });
    $('btnRecentAll').addEventListener('click', function () { go('games'); });
    $('homeRecentList').addEventListener('click', function (e) {
      const b = e.target.closest('[data-file]'); if (!b) return;
      const file = b.dataset.file;
      go('games');
      setTimeout(function () { showDrawer(file); }, 120);
    });
    $('aiModel').addEventListener('change', function () {
      const val = this.value; if (!val) return;
      saveSettings({ ai_model: val }, true).then(function () { toast('已切换模型：' + val, 'ok'); refresh(true); }).catch(function () {});
    });
    $('aiModeSeg').addEventListener('click', function (e) {
      const b = e.target.closest('button[data-mode]'); if (!b) return;
      saveSettings({ ai_mode: b.dataset.mode }, true).then(function () { toast('AI 模式：' + (b.dataset.mode === 'observe' ? '仅观察' : '接管按键'), 'ok'); refresh(true); }).catch(function () {});
    });
    $('aiGateCd').addEventListener('change', function () {
      saveSettings({ ai_gate_cd: this.checked }, true).then(function () { refresh(true); }).catch(function () {});
    });

    // knowledge
    $('btnKbAdd').addEventListener('click', function () { kbAdd(this); });
    $('btnKbExtract').addEventListener('click', function () { kbExtract(this); });
    $('kbCategory').addEventListener('change', function () {
      if (this.value === 'auto') setText($('kbHint'), '分类模型：workbuddy / deepseek-v4.1-flash · 自动归类为 忍者 / 密卷 / 通灵 / 通用操作');
      else setText($('kbHint'), '将按你选择的分类「' + kbCatLabel(this.value) + '」保存，不再调用自动分类');
    });
    $('kbList').addEventListener('click', function (e) {
      const b = e.target.closest('button'); if (!b) return;
      const row = b.closest('.kb-item'); if (!row) return;
      const id = row.dataset.id;
      const entries = ((S.kb.data || {}).entries) || [];
      const entry = entries.find(function (x) { return x.id === id; });
      if (b.hasAttribute('data-kb-edit') && entry) {
        S.kb.editing = { id: id, text: entry.text || '', category: entry.category || 'general', subject: entry.subject || '', summary: entry.summary || '', tags: (entry.tags || []).join('，') };
        renderKbList(); return;
      }
      if (b.hasAttribute('data-kb-cancel')) { S.kb.editing = null; renderKbList(); return; }
      if (b.hasAttribute('data-kb-save')) {
        const val = function (n) { const el = row.querySelector('[data-kb-field="' + n + '"]'); return el ? el.value : ''; };
        const tags = val('tags').split(/[,，]/).map(function (s) { return s.trim(); }).filter(function (s) { return !!s; }).slice(0, 6);
        kbPatch(b, id, { text: val('text'), category: val('category'), subject: val('subject'), summary: val('summary'), tags: tags }, '知识已更新', function () { S.kb.editing = null; });
        return;
      }
      if (b.hasAttribute('data-kb-reclass')) { kbPatch(b, id, { reclassify: true }, '已重新分类'); return; }
      if (b.hasAttribute('data-kb-approve')) { kbApprove(b, id); return; }
      if (b.hasAttribute('data-kb-reject')) { kbReject(b, id); return; }
      if (b.hasAttribute('data-kb-delete')) { kbDelete(b, id); return; }
    });
    $('kbList').addEventListener('change', function (e) {
      const cb = e.target.closest('input[data-kb-enable]'); if (!cb) return;
      const row = cb.closest('.kb-item'); if (!row) return;
      kbPatch(cb, row.dataset.id, { enabled: cb.checked }, cb.checked ? '已启用该条知识' : '已停用该条知识');
    });

    // games
    $('gameSearch').addEventListener('input', function () { S.games.search = this.value; if (S.overview) renderGames(S.overview); });
    $('gameFilters').addEventListener('click', function (e) {
      const b = e.target.closest('button[data-filter]'); if (!b) return;
      S.games.filter = b.dataset.filter;
      qsa('button', this).forEach(function (x) { x.classList.toggle('active', x === b); });
      if (S.overview) renderGames(S.overview);
    });
    $('gamesList').addEventListener('click', function (e) {
      const cb = e.target.closest('input.row-check');
      if (cb) {
        e.stopPropagation();
        const f = cb.dataset.file;
        if (cb.checked) S.games.selected.add(f); else S.games.selected.delete(f);
        const row = cb.closest('.game-row'); if (row) row.classList.toggle('sel', cb.checked);
        if (S.overview) renderBatch(S.overview);
        return;
      }
      const actBtn = e.target.closest('[data-act]');
      if (actBtn) {
        e.stopPropagation();
        const f = actBtn.dataset.file; const act = actBtn.dataset.act;
        gameAction([f], act);
        return;
      }
      if (e.target.closest('[data-detail]')) { showDrawer(e.target.closest('[data-detail]').dataset.detail); return; }
      const row = e.target.closest('.game-row');
      if (row) showDrawer(row.dataset.file);
    });
    $('batchDiscard').addEventListener('click', function () {
      const rows = ((S.overview || {}).recent || []).filter(function (r) { return S.games.selected.has(r.file) && r.status === 'done'; });
      gameAction(rows.map(function (r) { return r.file; }), 'discard');
    });
    $('batchRestore').addEventListener('click', function () {
      const rows = ((S.overview || {}).recent || []).filter(function (r) { return S.games.selected.has(r.file) && r.status === 'discarded'; });
      gameAction(rows.map(function (r) { return r.file; }), 'restore');
    });
    $('batchClear').addEventListener('click', function () { S.games.selected.clear(); if (S.overview) renderGames(S.overview); });
    $('btnGamesRefresh').addEventListener('click', function () { refresh(true); loadLogs(); toast('已刷新', 'ok'); });
    $('btnGamesOpenDir').addEventListener('click', function () { openDir('live'); });
    $('btnGamesBuild').addEventListener('click', function () { buildDataset(this); });
    $('drawerClose').addEventListener('click', hideDrawer);
    $('drawer').addEventListener('click', function (e) {
      if (e.target === this) { hideDrawer(); return; }
      const copyBtn = e.target.closest('[data-copy]');
      if (copyBtn) { copyText(copyBtn.dataset.copy); return; }
      const openBtn = e.target.closest('[data-open]');
      if (openBtn) { openDir(openBtn.dataset.open); return; }
      const actBtn = e.target.closest('[data-act]');
      if (actBtn) {
        const f = actBtn.dataset.file, act = actBtn.dataset.act;
        gameAction([f], act).then(function () { if (S.games.drawer === f) { /* refresh updates */ } });
      }
    });

    // train
    $('btnBuildDataset').addEventListener('click', function () { buildDataset(this); });
    $('btnStartTrain').addEventListener('click', function () { startTrain(this); });
    $('btnTrainOpenData').addEventListener('click', function () { openDir('data'); });
    $('btnTrainOpenCkpt').addEventListener('click', function () { openDir('ckpt'); });
    $('trainEpochs').addEventListener('input', function () {
      updateRange(this); setText($('trainEpochsVal'), this.value);
      const se = $('setEpochs'); if (se) se.value = this.value;
    });
    $('trainEpochs').addEventListener('change', function () { scheduleSettings({ train_epochs: Number(this.value) }); });
    $('modelList').addEventListener('click', function (e) {
      const b = e.target.closest('[data-use-model]'); if (!b || b.disabled) return;
      saveSettings({ ai_model: b.dataset.useModel }, true).then(function () { toast('已设为当前模型：' + b.dataset.useModel, 'ok'); refresh(true); }).catch(function () {});
    });

    // logs
    $('logTabs').addEventListener('click', function (e) {
      const b = e.target.closest('button[data-logtab]'); if (!b) return;
      S.logTab = b.dataset.logtab;
      qsa('button', this).forEach(function (x) { x.classList.toggle('active', x === b); });
      renderLogs();
    });
    $('logSearch').addEventListener('input', function () { S.logSearch = this.value; renderLogs(); });
    $('logFollow').addEventListener('change', function () { prefs.logFollow = this.checked; savePrefs(); });
    $('btnLogsRefresh').addEventListener('click', function () { loadLogs(); refresh(true); });

    // settings
    $('accentSwatches').addEventListener('click', function (e) {
      const b = e.target.closest('.swatch'); if (!b) return;
      setAccent(b.dataset.accent, e);
    });
    $('prefSilk').addEventListener('change', function () { prefs.silk = this.checked; savePrefs(); applyPrefs(); });
    $('prefGlass').addEventListener('change', function () { prefs.glass = this.checked; savePrefs(); applyPrefs(); });
    $('prefMotion').addEventListener('change', function () { prefs.motion = this.checked; savePrefs(); applyPrefs(); });
    $('prefLowPower').addEventListener('change', function () { prefs.lowPower = this.checked; savePrefs(); applyPrefs(); if (S.overview) renderSettings(S.overview); toast(prefs.lowPower ? '已开启省电模式' : '已关闭省电模式', 'ok'); });
    $('setOnTop').addEventListener('change', function () { prefs.onTop = this.checked; savePrefs(); pyApi('set_on_top', prefs.onTop).then(function () { toast(prefs.onTop ? '窗口已置顶' : '已取消置顶', 'ok'); }); });
    $('setAiMode').addEventListener('click', function (e) {
      const b = e.target.closest('button[data-mode]'); if (!b) return;
      saveSettings({ ai_mode: b.dataset.mode }, true).then(function () { toast('运行模式已保存', 'ok'); refresh(true); }).catch(function () {});
    });
    $('setGateCd').addEventListener('change', function () { saveSettings({ ai_gate_cd: this.checked }, true).then(function () { refresh(true); }).catch(function () {}); });
    $('setAiInterval').addEventListener('input', function () { updateRange(this); setText($('setAiIntervalVal'), Number(this.value).toFixed(2) + ' s'); scheduleSettings({ ai_interval: Number(this.value) }); });
    $('setHz').addEventListener('input', function () { updateRange(this); setText($('setHzVal'), this.value + ' Hz'); scheduleSettings({ hz: Number(this.value) }); });
    $('setEpochs').addEventListener('change', function () {
      let v = Math.max(5, Math.min(300, Number(this.value) || 45)); this.value = v;
      const tr = $('trainEpochs'); if (tr) { tr.value = Math.min(200, v); updateRange(tr); setText($('trainEpochsVal'), tr.value); }
      scheduleSettings({ train_epochs: v });
    });
    qsa('[data-open]').forEach(function (b) { if (b.closest('#drawer')) return; b.addEventListener('click', function () { openDir(b.dataset.open); }); });

    // palette
    $('paletteInput').addEventListener('input', function () { S.palette.idx = 0; renderPalette(); });
    $('paletteInput').addEventListener('keydown', function (e) {
      if (e.key === 'ArrowDown') { e.preventDefault(); if (S.palette.items.length) { S.palette.idx = (S.palette.idx + 1) % S.palette.items.length; renderPalette(); } }
      else if (e.key === 'ArrowUp') { e.preventDefault(); if (S.palette.items.length) { S.palette.idx = (S.palette.idx - 1 + S.palette.items.length) % S.palette.items.length; renderPalette(); } }
      else if (e.key === 'Enter') { e.preventDefault(); runPalette(S.palette.idx); }
    });
    $('paletteList').addEventListener('click', function (e) {
      const b = e.target.closest('.p-item'); if (!b) return;
      runPalette(Number(b.dataset.idx));
    });
    $('palette').addEventListener('click', function (e) { if (e.target === this) closePalette(); });

    // keyboard
    document.addEventListener('keydown', function (e) {
      const tag = (e.target && e.target.tagName) ? e.target.tagName.toLowerCase() : '';
      const typing = tag === 'input' || tag === 'textarea' || tag === 'select';
      if ((e.ctrlKey || e.metaKey) && String(e.key).toLowerCase() === 'k') { e.preventDefault(); if (S.palette.open) closePalette(); else openPalette(); return; }
      if (e.key === 'Escape') {
        if (S.palette.open) { closePalette(); return; }
        if (S.games.drawer) { hideDrawer(); return; }
      }
      if (e.key === 'F5') { e.preventDefault(); refresh(true); return; }
      if (!typing && !S.palette.open && !e.ctrlKey && !e.metaKey && !e.altKey) {
        const pages = ['home', 'games', 'train', 'logs', 'knowledge', 'settings'];
        const n = Number(e.key);
        if (n >= 1 && n <= 6) { go(pages[n - 1]); }
      }
    });

    document.addEventListener('visibilitychange', function () {
      if (!document.hidden) refresh(true);
      scheduleRefresh();
    });
    window.addEventListener('resize', moveNavIndicator);
  }

  /* ---------------- desktop integration ---------------- */
  function initDesktop() {
    if (S.desktop) return;
    S.desktop = true;
    document.body.classList.add('desktop');
    const row = $('onTopRow'); if (row) row.style.display = '';
    if (prefs.onTop) pyApi('set_on_top', true);
  }
  function initResize() {
    const st = { dir: null, sx: 0, sy: 0, x: 0, y: 0, w: 0, h: 0, busy: false };
    qsa('.rz').forEach(function (h) {
      h.addEventListener('pointerdown', function (e) {
        if (!S.desktop) return;
        if (e.button !== 0) return;
        e.preventDefault();
        try { h.setPointerCapture(e.pointerId); } catch (err) {}
        pyApi('get_bounds').then(function (b) {
          if (!b) return;
          st.dir = h.dataset.rz;
          st.sx = e.screenX; st.sy = e.screenY;
          st.x = Number(b.x) || 0; st.y = Number(b.y) || 0;
          st.w = Number(b.width) || window.innerWidth; st.h = Number(b.height) || window.innerHeight;
        });
      });
    });
    window.addEventListener('pointermove', function (e) {
      if (!st.dir) return;
      const dx = e.screenX - st.sx, dy = e.screenY - st.sy;
      const dir = st.dir, minW = 980, minH = 680;
      let x = st.x, y = st.y, w = st.w, h = st.h;
      if (dir.indexOf('e') >= 0) w = Math.max(minW, st.w + dx);
      if (dir.indexOf('s') >= 0) h = Math.max(minH, st.h + dy);
      if (dir.indexOf('w') >= 0) { w = Math.max(minW, st.w - dx); x = st.x + (st.w - w); }
      if (dir.indexOf('n') >= 0) { h = Math.max(minH, st.h - dy); y = st.y + (st.h - h); }
      if (!st.busy) {
        st.busy = true;
        requestAnimationFrame(function () {
          st.busy = false;
          pyApi('set_bounds', Math.round(x), Math.round(y), Math.round(w), Math.round(h));
        });
      }
    });
    window.addEventListener('pointerup', function () { st.dir = null; });
    window.addEventListener('pointercancel', function () { st.dir = null; });
  }

  function init() {
    bind();
    initResize();
    applyPrefs();
    renderSettingsSafe();
    window.addEventListener('pywebviewready', function () { initDesktop(); if (S.overview) renderSettings(S.overview); });
    if (window.pywebview) initDesktop();
    const hash = String(location.hash || '').replace('#', '');
    if (PAGE_TITLES[hash]) {
      qsa('.nav-item').forEach(function (b) { b.classList.toggle('active', b.dataset.page === hash); });
      qsa('.page').forEach(function (p) { p.classList.toggle('active', p.id === 'page-' + hash); });
      S.page = hash; setText($('tbPageName'), PAGE_TITLES[hash]);
    }
    if (hash === 'knowledge') loadKnowledge();
    requestAnimationFrame(moveNavIndicator);
    refresh(true);
  }
  function renderSettingsSafe() {
    applyPrefs();
    ['setAiInterval', 'setHz', 'trainEpochs'].forEach(function (id) { updateRange($(id)); });
  }
  window.addEventListener('error', function () { /* keep app alive */ });
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();
})();
