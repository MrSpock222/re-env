/* Kontrollzentrale renderer. Plain JS, no build step. Everything outside this page comes
   through window.kz (preload.js, or mock.js in the browser preview and UI tests). */
(() => {
  'use strict';
  const kz = window.kz;
  const $ = (s, el = document) => el.querySelector(s);
  const $$ = (s, el = document) => [...el.querySelectorAll(s)];
  const h = (tag, attrs = {}, ...kids) => {
    const el = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v === undefined || v === null || v === false) continue;
      if (k === 'class') el.className = v;
      else if (k === 'text') el.textContent = v;
      else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
      else if (k === 'style') el.style.cssText = v;
      else el.setAttribute(k, v === true ? '' : v);
    }
    for (const c of kids.flat()) if (c !== null && c !== undefined && c !== false) el.append(c instanceof Node ? c : String(c));
    return el;
  };

  const icon = (d) => {
    const NS = 'http://www.w3.org/2000/svg';
    const s = document.createElementNS(NS, 'svg');
    s.setAttribute('viewBox', '0 0 20 20');
    s.setAttribute('aria-hidden', 'true');
    const p = document.createElementNS(NS, 'path');
    p.setAttribute('d', d);
    s.append(p);
    return s;
  };

  // ---------------------------------------------------------------- vocabulary
  const STATUS = {
    running: 'läuft', planning: 'plant', pending: 'wartet', queued: 'wartet', paused: 'pausiert',
    completed: 'fertig', done: 'fertig', failed: 'fehlgeschlagen', stopped: 'gestoppt', cancelled: 'abgebrochen',
    timeout: 'Zeit abgelaufen', idle: 'still',
  };
  const ACTIVE = new Set(['running', 'planning', 'pending', 'queued']);
  const SEVS = [['critical', 'kritisch'], ['high', 'hoch'], ['medium', 'mittel'], ['low', 'niedrig'], ['info', 'info']];
  const ROLE = { planner: 'Planer', worker: 'Worker', chat: 'Chat', reporter: 'Bericht', decompose: 'Zielzerlegung', goal: 'Zielzerlegung', agent: 'Agent' };
  const MODE_HINT = {
    static: 'Die Datei wird nie ausgeführt. re-tools, Ghidra und ImHex lesen nur.',
    dynamic: 'Die Datei darf laufen, aber nur isoliert: im ARTEX-Sandbox-Container oder in der Windows Sandbox ohne Netz, nie auf diesem Rechner.',
    auto: 'Die Agenten beginnen statisch und schalten selbst dazu, was das Ziel braucht (dynamischer Lauf, Sandbox-Netz für vertrauenswürdige Dateien), jeweils mit Begründung.',
  };
  const WEB_HINT = {
    passive: 'Nur Aufklärung und Lesen: Seiten, Header, TLS, JavaScript. Keine Angriffe.',
    active: 'Echte Schwachstellentests im Scope, aber nicht zerstörerisch: kein DoS, kein Brute Force, keine Datenänderung.',
    auto: 'Beginnt passiv und schaltet aktive Tests dort ein, wo das Ziel es braucht, nicht zerstörerisch.',
  };
  const TERMS = [
    ['agents', 'Agenten'], ['protokoll', 'RE-Protokoll'], ['jobs', 'Analysen'], ['launcher', 'Launcher'], ['follow', 'Ghidra'],
  ];
  const MAX_LINES = 3000;
  const DEFAULT_MODELS = [{ key: 'opus', label: 'Opus 5.5' }, { key: 'sonnet', label: 'Sonnet 5.5' }, { key: 'mythos', label: 'Mythos 5.2' }, { key: 'haiku', label: 'Haiku 5.5' }];

  const S = {
    hello: null, platform: 'macos', settings: {}, bridgeUp: false,
    status: null, preflight: null, preflightAt: 0, preflightOk: false,
    tasks: [], taskId: null, pinned: false, task: null, taskErr: '',
    runs: [], run: null, llm: null,
    logs: Object.fromEntries(TERMS.map(([k]) => [k, []])), unread: {}, term: 'agents', filter: '',
    jobs: new Map(), now: [],
    focus: null, focusAt: 0,
    mon: { pin: null, sources: [], current: null, stream: null, streamId: null, busy: false },
    // the tool container (re_gui.py): Ghidra Live, ImHex, DIE drawn inside the monitor
    gui: { state: 'unknown', running: false, url: '', image: false, starting: false, line: '', err: '', autoTried: false },
    big: false,
  };
  const GUI_TOOLS = new Set(['ghidra', 'imhex', 'die']);

  const fmtTime = (ms) => new Date(ms).toTimeString().slice(0, 8);
  const ago = (ms) => {
    const s = Math.max(0, Math.round((Date.now() - ms) / 1000));
    if (s < 60) return `${s} s`;
    if (s < 3600) return `${Math.round(s / 60)} min`;
    return `${Math.round(s / 360) / 10} h`;
  };
  const bytes = (n) => (n == null ? '' : n < 1024 ? `${n} B` : n < 1048576 ? `${(n / 1024).toFixed(1)} KB` : n < 1073741824 ? `${(n / 1048576).toFixed(1)} MB` : `${(n / 1073741824).toFixed(2)} GB`);
  const base = (p) => String(p || '').split(/[\\/]/).filter(Boolean).pop() || p;

  function toast(text, kind = '') {
    const t = h('div', { class: `toast ${kind}`, role: kind === 'err' ? 'alert' : 'status', text });
    $('#toasts').append(t);
    setTimeout(() => t.remove(), kind === 'err' ? 9000 : 5000);
  }

  async function call(cmd, args, timeout) {
    try {
      return await kz.bridge(cmd, args, timeout);
    } catch (e) {
      throw new Error(String(e.message || e).replace(/^Error invoking remote method '[^']+': (Error: )?/, ''));
    }
  }

  function confirmBox(title, text, yes) {
    const d = $('#confirmDlg');
    $('#confirmTitle').textContent = title;
    $('#confirmText').textContent = text;
    $('#confirmYes').textContent = yes;
    d.returnValue = '';
    d.showModal();
    return new Promise((res) => d.addEventListener('close', () => res(d.returnValue === 'yes'), { once: true }));
  }

  // ---------------------------------------------------------------- layout & splitters
  function applyLayout(l) {
    const root = document.documentElement.style;
    // narrow windows give up sidebar width first, then the right column; the console keeps 340 px
    const w = window.innerWidth;
    const left = Math.round(Math.max(200, Math.min(420, l.left || 292, w * 0.26)));
    const right = Math.round(Math.max(300, Math.min(w - left - 10 - 340, w * (l.right || 0.36))));
    root.setProperty('--left', `${left}px`);
    root.setProperty('--right', `${right}px`);
    root.setProperty('--mon', `${Math.round((l.monitor || 0.56) * 100)}%`);
  }
  function layout() {
    return S.settings.layout || { left: 292, right: 0.36, monitor: 0.56 };
  }
  function splitters() {
    for (const el of $$('.split')) {
      const kind = el.dataset.split;
      el.addEventListener('dblclick', () => {
        const l = { ...layout() };
        if (kind === 'left') l.left = 292;
        if (kind === 'right') l.right = 0.36;
        if (kind === 'monitor') l.monitor = 0.56;
        S.settings.layout = l;
        applyLayout(l);
        kz.settings({ layout: l });
      });
      el.addEventListener('pointerdown', (e) => {
        e.preventDefault();
        el.setPointerCapture(e.pointerId);
        el.classList.add('dragging');
        document.body.classList.add('dragging');
        const l = { ...layout() };
        const rightBox = $('#right').getBoundingClientRect();
        const move = (ev) => {
          if (kind === 'left') l.left = Math.round(ev.clientX);
          if (kind === 'right') l.right = Math.max(0.2, Math.min(0.62, (window.innerWidth - ev.clientX) / window.innerWidth));
          if (kind === 'monitor') l.monitor = Math.max(0.18, Math.min(0.85, (ev.clientY - rightBox.top) / rightBox.height));
          applyLayout(l);
        };
        const up = () => {
          el.removeEventListener('pointermove', move);
          el.classList.remove('dragging');
          document.body.classList.remove('dragging');
          S.settings.layout = l;
          kz.settings({ layout: l });
        };
        el.addEventListener('pointermove', move);
        el.addEventListener('pointerup', up, { once: true });
      });
    }
    window.addEventListener('resize', () => applyLayout(layout()));
  }

  // ---------------------------------------------------------------- suite status
  function renderSuite() {
    const ul = $('#suiteList');
    ul.textContent = '';
    const pre = S.preflight;
    const parts = (S.status && S.status.parts) || [];
    const remote = S.settings.artexMode === 'remote';
    if (!S.bridgeUp && !parts.length) {
      ul.append(h('li', { class: 'err' }, h('span', { class: 'state-dot err' }), h('span', { class: 'name', text: 'Verbindung zur Suite' }),
        h('span', { class: 'detail', text: S.bridgeErr || 'startet …' })));
      return;
    }
    for (const p of parts) {
      let state = p.ok ? 'ok' : 'err';
      let detail = p.detail || (p.ok ? '' : 'nicht erreichbar');
      if (pre && pre.parts[p.name]) {
        const x = pre.parts[p.name];
        if (x.state === 'running') state = 'busy';
        if (x.detail && !p.ok) detail = x.detail;
      }
      if (remote && p.key !== 'artex') detail = `lokal: ${detail || (p.ok ? 'ok' : 'aus')}`;
      ul.append(h('li', { class: state === 'err' ? 'err' : '' }, h('span', { class: `state-dot ${state}` }),
        h('span', { class: 'name' }, h('span', { text: p.name })), detail ? h('span', { class: 'detail', title: detail, text: detail }) : null));
    }
    if (pre && pre.running) {
      const cur = Object.entries(pre.parts).find(([, v]) => v.state === 'running');
      ul.append(h('li', {}, h('span', { class: 'state-dot busy' }), h('span', { class: 'name', text: 'Prüfe …' }),
        h('span', { class: 'detail', text: cur ? `${cur[0]} wird geprüft und bei Bedarf gestartet` : '' })));
    }
    renderStatusbar();
    renderConsoleDown();
  }

  // ---------------------------------------------------------------- which model works where
  // Niklas (2026-12-15): see when ARTEX's failover puts the backup model to work, and for which
  // agent. The bridge reads ARTEX's pool and its per-call ledger; switches come back as events.
  const hhmm = (t) => new Date(t * 1000).toLocaleTimeString('de-DE', { hour: '2-digit', minute: '2-digit' });
  const shortModel = (l) => String(l || '?').replace(/ V\d[\d.]* Flash \d{4}/, ' Flash').replace(/ 35B A3B/, '');

  async function pollModels() {
    if (!S.taskId || !part('artex') || !part('artex').ok) return;
    try {
      const st = await call('llm', { task: S.taskId }, 40000);
      S.llm = st;
      for (const e of st.events || []) announceModel(e);
    } catch (e) {
      S.llm = null;
    }
    renderModels();
    renderStatusbar();
  }

  function announceModel(e) {
    const text = e.text + (e.reason ? ` (Grund: ${e.reason})` : '');
    toast(text, e.kind === 'backup' || e.kind === 'blocked' ? 'warn' : '');
    pushNow({ t: Date.now(), text, kind: 'model', who: e.agent || '' });
    try {
      // a system notification too, so the switch is seen while the window is in the back
      if (typeof Notification !== 'undefined') new Notification(e.kind === 'backup' || e.kind === 'blocked' ? 'Backup-Modell springt ein' : 'Hauptmodell arbeitet wieder', { body: text, silent: false });
    } catch { /* no notifications here */ }
  }

  function renderModels() {
    const box = $('#modelBox');
    const st = S.llm;
    $('#blkModels').hidden = !st || !st.primary || !st.primary.model;
    if ($('#blkModels').hidden) return;
    box.textContent = '';
    $('#modelNote').textContent = S.taskId ? `Task #${S.taskId}` : '';
    if (st.backup_active) {
      const who = st.backup_agents && st.backup_agents.length ? st.backup_agents.join(', ') : 'alle Agenten';
      const bk = (st.agents || []).find((a) => a.backup && a.recent);
      box.append(h('div', { class: 'model-banner backup', role: 'status' },
        h('b', { text: 'BACKUP aktiv' }), ` ${who}: ${bk ? shortModel(bk.model_label) : shortModel((st.backups[0] || {}).label)}`,
        h('span', { class: 'why', text: [st.blocked ? `${shortModel(st.primary.label)} gesperrt, noch ${Math.max(1, Math.round(st.primary.cooldown / 60))} min` : '', bk ? `seit ${hhmm(bk.t)}` : '', st.reason ? `Grund: ${st.reason}` : ''].filter(Boolean).join(' · ') })));
    } else {
      box.append(h('div', { class: 'model-banner' }, `Alle auf ${shortModel(st.primary.label)}`,
        h('span', { class: 'why', text: st.backups && st.backups.length ? `Backup bereit: ${st.backups.map((b) => shortModel(b.label)).join(', ')}` : 'kein Backup eingerichtet' })));
    }
    const ul = h('ul', { class: 'models' });
    for (const a of st.agents || []) {
      ul.append(h('li', { class: [a.backup ? 'backup' : '', a.backup && !a.recent ? 'old' : '', a.status === 'error' ? 'error' : ''].filter(Boolean).join(' '), title: `${a.profile}\nletzter Aufruf ${hhmm(a.t)}${a.status === 'error' ? ', mit Fehler' : ''}` },
        h('span', { class: 'who', text: a.label }),
        h('span', { class: 'm' }, a.backup ? h('span', { class: 'chip-backup', text: 'BACKUP' }) : null, shortModel(a.model_label).replace(/ Uncensored$/, '')),
        h('span', { class: 't', text: hhmm(a.t) })));
    }
    if (!(st.agents || []).length) ul.append(h('li', {}, h('span', { class: 'who', text: st.usage ? 'Noch kein Aufruf' : 'Nur lokal sichtbar' })));
    box.append(ul);
  }

  function part(key) {
    return ((S.status && S.status.parts) || []).find((p) => p.key === key);
  }

  async function pollStatus() {
    try {
      S.status = await call('status', {}, 45000);
      S.bridgeUp = true;
    } catch (e) {
      S.bridgeErr = e.message;
    }
    renderSuite();
    renderAgents();
  }

  async function runPreflight() {
    if (S.preflight && S.preflight.running) return;
    S.preflight = { running: true, parts: {} };
    $('#btnCheck').disabled = true;
    $('#btnCheck').textContent = 'Prüfe …';
    renderSuite();
    try {
      const r = await call('preflight', {}, 15 * 60 * 1000);
      S.preflightOk = r.ok;
      S.preflightAt = Date.now();
      if (S.settings.embedTools !== false && kz.focusSelf) kz.focusSelf();
      toast(r.ok ? 'Suite bereit.' : 'Suite nicht vollständig: Details links unter Suite.', r.ok ? 'ok' : 'err');
    } catch (e) {
      toast(`Suite-Prüfung: ${e.message}`, 'err');
    } finally {
      S.preflight.running = false;
      $('#btnCheck').disabled = false;
      $('#btnCheck').textContent = 'Suite prüfen';
      await pollStatus();
      setTimeout(() => { S.preflight = null; renderSuite(); }, 30000);
    }
  }

  // ---------------------------------------------------------------- tasks
  async function pollTasks() {
    if (!part('artex') || !part('artex').ok) return;
    try {
      S.tasks = await call('tasks', {}, 30000);
    } catch (e) {
      S.taskErr = e.message;
      return;
    }
    if (!S.pinned) {
      const job = [...S.jobs.values()].reverse().find((j) => j.task);
      const active = S.tasks.find((t) => ACTIVE.has(t.status));
      const pick = (job && job.task) || (active && active.id) || (S.taskId) || (S.tasks[0] && S.tasks[0].id);
      if (pick && pick !== S.taskId) selectTask(pick, false);
    }
    renderTaskButton();
  }

  async function pollTask() {
    if (!S.taskId || !part('artex') || !part('artex').ok) return;
    try {
      S.task = await call('task', { id: S.taskId }, 30000);
      S.taskErr = '';
    } catch (e) {
      S.taskErr = e.message;
    }
    renderRun();
    renderFindings();
    renderApprovals();
    renderTaskButton();
  }

  function selectTask(id, pinned = true) {
    S.taskId = String(id);
    S.pinned = pinned;
    S.task = S.tasks.find((t) => t.id === S.taskId) ? { ...S.tasks.find((t) => t.id === S.taskId), items: [], pending: [] } : null;
    renderRun();
    renderTaskButton();
    pollTask();
    if (pinned) navigate('task');
  }

  function renderTaskButton() {
    const t = S.task || S.tasks.find((x) => x.id === S.taskId);
    $('#taskLabel').textContent = t ? `#${t.id}  ${t.name || 'ohne Namen'}` : 'Kein Lauf gewählt';
    $('#taskDot').className = `state-dot ${t ? (ACTIVE.has(t.status) ? 'running' : t.status === 'paused' ? 'paused' : t.status === 'failed' ? 'failed' : 'done') : ''}`;
  }

  function openTaskMenu() {
    const m = $('#taskMenu');
    if (!m.hidden) return closeTaskMenu();
    m.textContent = '';
    if (!S.tasks.length) m.append(h('div', { class: 'menu-empty', text: part('artex') && part('artex').ok ? 'Noch keine Läufe. „Neue Analyse“ startet einen.' : 'ARTEX läuft nicht.' }));
    for (const t of S.tasks.slice(0, 60)) {
      const total = Object.values(t.findings || {}).reduce((a, b) => a + b, 0);
      m.append(h('button', { class: 'menu-item', role: 'option', 'aria-selected': t.id === S.taskId ? 'true' : 'false', onclick: () => { closeTaskMenu(); selectTask(t.id); } },
        h('span', { class: `state-dot ${ACTIVE.has(t.status) ? 'running' : t.status === 'failed' ? 'failed' : t.status === 'paused' ? 'paused' : 'done'}` }),
        h('span', { class: 'id', text: `#${t.id}` }), h('span', { text: t.name || 'ohne Namen' }),
        h('span', { class: 'meta', text: `${STATUS[t.status] || t.status}${total ? `, ${total} Findings` : ''}` })));
    }
    m.hidden = false;
    $('#taskBtn').setAttribute('aria-expanded', 'true');
  }
  function closeTaskMenu() {
    $('#taskMenu').hidden = true;
    $('#taskBtn').setAttribute('aria-expanded', 'false');
  }

  function renderRun() {
    const box = $('#runBox');
    box.textContent = '';
    const t = S.task;
    if (!t) {
      box.append(h('p', { class: 'empty', text: S.tasks.length ? 'Oben einen Lauf wählen.' : 'Noch kein Lauf. Ziehe eine Datei oder einen Link ins Fenster.' }));
      return;
    }
    box.append(h('p', { class: 'run-name', text: t.name || `Task ${t.id}` }));
    const meta = h('p', { class: 'run-meta' }, h('span', { class: `status ${ACTIVE.has(t.status) ? 'running' : ''}`, text: STATUS[t.status] || t.status || '?' }), h('span', { text: `Task #${t.id}` }));
    if (t.sources && t.sources.length) meta.append(h('span', { text: `baut auf ${t.sources.map((s) => `#${s}`).join(', ')}` }));
    box.append(meta);
    if (t.goals_total) {
      const pct = Math.round(100 * (t.goals_met || 0) / t.goals_total);
      box.append(h('div', { class: 'meter' }, h('div', { class: 'meter-label' }, h('span', { text: 'Ziele' }), h('span', { text: `${t.goals_met || 0} von ${t.goals_total}` })),
        h('div', { class: 'bar' }, h('span', { class: 'fill', style: `width:${pct}%` }))));
    }
    const f = t.findings || {};
    box.append(h('div', { class: 'sevs' }, SEVS.map(([k, l]) => h('div', { class: `sev ${f[k] ? '' : 'zero'}`, style: `--c: var(--sev-${k})`, title: `${f[k] || 0} ${l}` }, h('b', { text: f[k] || 0 }), l))));
    const act = h('div', { class: 'run-actions' },
      h('button', { class: 'btn small', onclick: () => navigate('task') }, 'In der Konsole'),
      t.folder_exists ? h('button', { class: 'btn small', onclick: () => kz.openPath(t.folder) }, 'Ordner') : null,
      ACTIVE.has(t.status) || t.status === 'paused' ? h('button', { class: 'btn small', onclick: () => markDone(t) }, 'Als erledigt markieren') : null);
    box.append(act);
    const job = [...S.jobs.values()].reverse().find((j) => j.task === t.id && j.state === 'running');
    if (job) {
      box.append(h('p', { class: 'watch-line' }, h('span', { class: 'state-dot running' }), 'RE Start überwacht diesen Lauf und startet Ausgefallenes neu.'));
    }
    if (S.taskErr) box.append(h('p', { class: 'hint warn-text', text: S.taskErr }));
  }

  async function markDone(t) {
    const yes = await confirmBox(`Task #${t.id} als erledigt markieren?`, 'Die Agenten hören auf. Findings, Fakten, Dateien und Bericht bleiben; offene Ziele zählen als nicht abgedeckt.', 'Als erledigt markieren');
    if (!yes) return;
    try {
      toast(await call('complete', { id: t.id }), 'ok');
      pollTask();
    } catch (e) {
      toast(e.message, 'err');
    }
  }

  function renderFindings() {
    const ul = $('#findingList');
    ul.textContent = '';
    const items = (S.task && S.task.items) || [];
    const order = Object.fromEntries(SEVS.map(([k], i) => [k, i]));
    const sorted = [...items].sort((a, b) => (order[a.severity] ?? 9) - (order[b.severity] ?? 9));
    $('#findingCount').textContent = items.length ? items.length : '';
    $('#blkFindings').hidden = !S.task;
    if (!items.length) {
      ul.append(h('li', { class: 'empty', text: S.task ? 'Noch keine.' : '' }));
      return;
    }
    for (const it of sorted.slice(0, 12)) {
      const sev = SEVS.find(([k]) => k === it.severity) || SEVS[4];
      ul.append(h('li', { class: 'finding', style: `--c: var(--sev-${sev[0]})`, title: it.name, onclick: () => navigate('finding', it.id) },
        h('span', { class: 'sevtag', text: sev[1] }), h('span', {}, it.name, it.inherited ? h('span', { class: 'src', text: ` aus #${it.source}` }) : null)));
    }
    if (items.length > 12) ul.append(h('li', { class: 'finding', onclick: () => navigate('findings') }, h('span'), h('span', { class: 'src', text: `alle ${items.length} in der Konsole` })));
  }

  function renderApprovals() {
    const blk = $('#blkApprovals');
    const box = $('#approvalBox');
    const t = S.task;
    const pending = (t && t.pending) || [];
    const auto = ((t && t.auto_approvals) || []).filter((a) => a.decision === 'allowed');
    blk.hidden = !pending.length && !auto.length;
    box.textContent = '';
    for (const p of pending) {
      box.append(h('div', { class: 'approval' }, h('div', { class: 'target', text: p.target || '?' }), h('div', { class: 'reason', text: p.reason || '' })));
    }
    if (pending.length) box.append(h('button', { class: 'btn small primary', onclick: () => navigate('approvals') }, pending.length === 1 ? 'Freigabe entscheiden' : `${pending.length} Freigaben entscheiden`));
    if (auto.length) box.append(h('p', { class: 'auto-ok', text: `Automatisch freigegeben: ${auto.slice(-3).map((a) => a.target).join(', ')}${auto.length > 3 ? ` und ${auto.length - 3} weitere` : ''}` }));
  }

  // ---------------------------------------------------------------- agents & "Gerade"
  function renderAgents() {
    const ul = $('#agentList');
    ul.textContent = '';
    const engineRuns = new Set(((S.status && S.status.runs) || []).map((r) => r.run_id));
    const live = S.runs.filter((r) => r.state === 'running' || engineRuns.has(r.id));
    $('#agentCount').textContent = live.length ? live.length : '';
    if (!live.length) {
      ul.append(h('li', { class: 'empty', text: S.runs.length ? 'Gerade arbeitet kein Agent.' : 'Agenten erscheinen hier, sobald ARTEX einen Lauf startet.' }));
    }
    for (const r of live.slice(0, 10)) {
      const name = ROLE[r.role] || r.role;
      ul.append(h('li', { class: `agent ${S.run === r.id ? 'selected' : ''}`, title: `${r.id}\n${r.model} / ${r.effort}`, onclick: () => { S.run = S.run === r.id ? null : r.id; setTerm('agents'); renderAgents(); } },
        h('span', { class: 'state-dot running' }),
        h('span', {}, h('span', { class: 'role', text: name }), r.task ? h('span', { class: 'stats', text: `  Task #${r.task}` }) : null),
        h('span', { class: 'stats', text: `${r.tools} Aufrufe, ${r.started ? ago(r.started) : ago(r.last)}` }),
        h('span', { class: 'last', text: r.lastAction || 'startet …' })));
    }
    const finished = S.runs.filter((r) => !live.includes(r)).slice(0, 3);
    if (finished.length && live.length < 4) {
      for (const r of finished) {
        ul.append(h('li', { class: `agent ${S.run === r.id ? 'selected' : ''}`, onclick: () => { S.run = S.run === r.id ? null : r.id; setTerm('agents'); renderAgents(); } },
          h('span', { class: `state-dot ${r.state === 'failed' ? 'failed' : 'done'}` }),
          h('span', { class: 'role', text: ROLE[r.role] || r.role }),
          h('span', { class: 'stats', text: `${STATUS[r.state] || r.state}, vor ${ago(r.ended || r.last)}` })));
      }
    }
  }

  function pushNow(item) {
    S.now.unshift(item);
    S.now = S.now.slice(0, 40);
    scheduleNow();
  }
  let nowTimer = null;
  function scheduleNow() {
    if (nowTimer) return;
    nowTimer = setTimeout(() => { nowTimer = null; renderNow(); }, 250);
  }
  function renderNow() {
    const ol = $('#nowList');
    ol.textContent = '';
    if (!S.now.length) {
      ol.append(h('li', { class: 'empty', text: 'Hier steht, woran die Agenten gerade arbeiten.' }));
      return;
    }
    S.now.slice(0, 7).forEach((n, i) => {
      const what = n.tool ? h('span', {}, h('span', { class: 'tool-name', text: n.tool }), n.rest ? ` ${n.rest}` : '') : n.text;
      ol.append(h('li', { class: `${n.kind || ''} ${i === 0 ? 'first' : ''}` }, h('span', { class: 'what' }, what), h('span', { class: 'when', text: ago(n.t) }), h('span', { class: 'who', text: n.who || '' })));
    });
  }

  // ---------------------------------------------------------------- terminals
  function parseLine(source, raw) {
    let t = Date.now();
    let who = '';
    let msg = raw;
    let kind = '';
    const hm = /^(\d{2}:\d{2}:\d{2})\s{1,2}(.*)$/.exec(raw);
    const full = /^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2}:\d{2})(?:,\d+)? (.*)$/.exec(raw);
    if (full) {
      t = new Date(`${full[1]}T${full[2]}`).getTime() || t;
      msg = full[3];
    } else if (hm) {
      const [H, M, Sx] = hm[1].split(':').map(Number);
      const d = new Date();
      d.setHours(H, M, Sx, 0);
      if (d.getTime() - Date.now() > 60000) d.setDate(d.getDate() - 1);
      t = d.getTime();
      msg = hm[2];
    }
    if (source === 'protokoll') {
      if (/^>\s/.test(msg)) { kind = 'call'; msg = msg.slice(2); }
      else if (/^\s*=\s/.test(msg)) { kind = /ERROR/.test(msg) ? 'err' : 'res'; msg = msg.replace(/^\s*=\s/, '= '); }
      else if (/^#\s?/.test(msg)) { kind = 'note'; msg = msg.replace(/^#\s?/, ''); }
    } else if (source === 'launcher') {
      if (/ERROR|Traceback|failed|crashed/i.test(msg)) kind = 'err';
      else if (/WARN|not available|missing/i.test(msg)) kind = 'warn';
      else if (/finished|started|claimed/i.test(msg)) kind = 'ok';
    } else if (source === 'follow') {
      kind = /error|Error/.test(msg) ? 'err' : 'res';
    }
    return { t, who, msg, kind };
  }

  function addLines(source, lines) {
    const buf = S.logs[source];
    for (const l of lines) buf.push(l);
    if (buf.length > MAX_LINES) buf.splice(0, buf.length - MAX_LINES);
    if (source !== S.term) {
      S.unread[source] = (S.unread[source] || 0) + lines.length;
      renderTabs();
    } else {
      appendToTerm(lines);
    }
  }

  function lineEl(l) {
    const el = h('div', { class: `ln ${l.kind || ''}`, 'data-run': l.run || '' }, h('time', { text: fmtTime(l.t) }), h('span', { class: 'who', text: l.who || '' }), h('span', { class: 'msg', text: l.msg }));
    if (!visible(l)) el.classList.add('hidden');
    return el;
  }
  function visible(l) {
    if (S.term === 'agents' && S.run && l.run !== S.run) return false;
    if (S.filter && !`${l.who} ${l.msg}`.toLowerCase().includes(S.filter)) return false;
    return true;
  }

  function atBottom(el) {
    return el.scrollHeight - el.scrollTop - el.clientHeight < 40;
  }
  function appendToTerm(lines) {
    const term = $('#term');
    const stick = atBottom(term);
    const frag = document.createDocumentFragment();
    for (const l of lines) frag.append(lineEl(l));
    const empty = $('.term-empty', term);
    if (empty) empty.remove();
    term.append(frag);
    while (term.childElementCount > MAX_LINES) term.firstElementChild.remove();
    if (stick) term.scrollTop = term.scrollHeight;
    else $('#btnJump').hidden = false;
  }

  const TERM_EMPTY = {
    agents: 'Jeder Planer- und Worker-Lauf erscheint hier live: Werkzeugaufrufe, Ergebnisse, Notizen.',
    protokoll: 'Jeder re-tools-Aufruf und jede Notiz der Agenten (live_note) erscheint hier.',
    jobs: 'Analysen, die du hier startest, schreiben ihre Ausgabe hierher (RE Start).',
    launcher: 'Das Protokoll des Claude-Launchers von ARTEX.',
    follow: 'Wohin Ghidra Live den Agenten folgt.',
  };
  function renderTerm() {
    const term = $('#term');
    term.textContent = '';
    const lines = S.logs[S.term];
    if (!lines.length) term.append(h('div', { class: 'term-empty', text: TERM_EMPTY[S.term] }));
    const frag = document.createDocumentFragment();
    for (const l of lines) frag.append(lineEl(l));
    term.append(frag);
    term.scrollTop = term.scrollHeight;
    $('#btnJump').hidden = true;
  }
  function renderTabs() {
    const tabs = $('#termTabs');
    tabs.textContent = '';
    for (const [k, l] of TERMS) {
      const n = S.unread[k] || 0;
      tabs.append(h('button', { role: 'tab', class: S.term === k ? 'on' : '', 'aria-selected': S.term === k ? 'true' : 'false', onclick: () => setTerm(k) },
        k === 'agents' && S.run ? `${l}: ${S.run.slice(0, 8)}` : l, n && S.term !== k ? h('span', { class: 'badge', text: n > 999 ? '999+' : n }) : null));
    }
  }
  function setTerm(k) {
    S.term = k;
    S.unread[k] = 0;
    renderTabs();
    renderTerm();
  }

  // ---------------------------------------------------------------- tool monitor
  // the window an agent works in: in the container the tool itself (on Windows the sandbox
  // tools would otherwise mean the sandbox window)
  function focusWindow(f) {
    if (!f) return null;
    return S.gui.running && GUI_TOOLS.has(f.tool) ? f.tool : f.window;
  }
  function liveWindow() {
    return S.focus && Date.now() - S.focus.t < 25000 ? focusWindow(S.focus) : null;
  }

  // ---- tool container: status, start, windows
  async function pollGui() {
    if (!S.bridgeUp && !S.hello.demo) return;
    try {
      const st = await call('gui_status', {}, 30000);
      const was = S.gui.running;
      Object.assign(S.gui, st || {}, { err: S.gui.starting ? S.gui.err : '' });
      if (S.gui.running !== was) { S.mon.current = null; S.mon.sig = ''; mountGui(); pollSources(); }
      // an image that is already built starts by itself; the first build waits for a click.
      // A container that still runs an older image (after an update) is restarted once.
      const stale = S.gui.running && S.gui.outdated;
      if (((!S.gui.running && S.gui.image && !S.gui.outdated) || stale) && S.gui.state !== 'no-docker' && !S.gui.autoTried && !S.gui.starting) {
        S.gui.autoTried = true;
        startGui();
      }
    } catch (e) {
      S.gui.state = 'error';
    }
    renderMonitor();
  }

  async function startGui() {
    if (S.gui.starting) return;
    S.gui.starting = true;
    S.gui.err = '';
    S.gui.line = S.gui.image ? 'Tool-Container startet …' : 'Tool-Container wird eingerichtet (einmalig, meist ein paar Minuten) …';
    S.mon.sig = '';
    renderMonitor();
    addLines('jobs', [{ t: Date.now(), who: 'Tools', msg: S.gui.line, kind: 'sys' }]);
    try {
      const r = await call('gui_start', {}, 45 * 60 * 1000);
      addLines('jobs', [{ t: Date.now(), who: 'Tools', msg: `Tool-Container ${r}`, kind: 'ok' }]);
    } catch (e) {
      S.gui.err = e.message;
      addLines('jobs', [{ t: Date.now(), who: 'Tools', msg: e.message, kind: 'err' }]);
    } finally {
      S.gui.starting = false;
      S.mon.sig = '';
      await pollGui();
    }
  }

  // the container's screen: one webview (in the preview a stand-in), kept while it runs
  let guiView = null;
  function mountGui() {
    const stage = $('#stage');
    if (!S.gui.running) {
      if (guiView) { guiView.remove(); guiView = null; }
      stage.classList.remove('gui');
      return;
    }
    stage.classList.add('gui');
    if (guiView) return;
    if (!window.kz.isElectron) {
      guiView = h('div', { class: 'gui-view gui-stand-in' }, h('p', { text: 'Bildschirm des Tool-Containers (in der App bedienbar)' }));
    } else {
      guiView = document.createElement('webview');
      guiView.className = 'gui-view';
      guiView.setAttribute('partition', 'persist:re-gui');
      guiView.setAttribute('webpreferences', 'contextIsolation=yes,sandbox=yes');
      guiView.setAttribute('src', S.gui.url || 'http://127.0.0.1:6080/kz.html');
      // the container restarted or was not up yet: try again
      guiView.addEventListener('did-fail-load', (e) => { if (e.errorCode !== -3) setTimeout(() => guiView && guiView.reload(), 3000); });
    }
    stage.prepend(guiView);
  }

  async function pollSources() {
    if (S.mon.busy) return;
    if (S.gui.running) return pollGuiSources();
    // macOS: without Screen Recording there is nothing to see; ask once (the system dialog), then wait
    if (S.platform === 'macos' && S.screen && S.screen !== 'granted') {
      if (S.mon.asked) { renderMonitor(); return; }
      S.mon.asked = true;
    }
    S.mon.busy = true;
    try {
      // thumbnails cost a capture of every window: every third poll, or when the list changed
      S.mon.tick = (S.mon.tick || 0) + 1;
      const thumbs = S.mon.tick % 3 === 1 || !S.mon.sources.length;
      const list = await kz.sources(thumbs);
      if (!thumbs) {
        const old = new Map(S.mon.sources.map((x) => [x.id, x.thumb]));
        for (const x of list) x.thumb = old.get(x.id) || '';
        if (list.some((x) => !old.has(x.id))) S.mon.tick = 0;   // new window: thumbnails next time
      }
      S.mon.sources = list;
      if (S.mon.errFromList) { S.mon.err = ''; S.mon.errFromList = false; }
    } catch (e) {
      S.mon.sources = [];
      S.mon.err = monitorError(e);
      S.mon.errFromList = true;
      // macOS refuses the window list until Screen Recording is allowed: show that panel instead
      if (S.platform === 'macos') S.screen = await kz.screenAccess().catch(() => S.screen);
    } finally {
      S.mon.busy = false;
    }
    chooseSource();
    renderMonitor();
  }

  // container windows; on Windows the sandbox (x64dbg, Procmon) stays a captured real window
  async function pollGuiSources() {
    S.mon.busy = true;
    try {
      const list = (await call('gui_windows', {}, 15000) || []).map((w) => ({ ...w, kind: 'gui', label: toolLabel(w.tool), thumb: '' }));
      let real = [];
      if (S.platform === 'windows') {
        real = (await kz.sources(false).catch(() => [])).filter((x) => !GUI_TOOLS.has(x.tool));
      }
      S.mon.sources = [...list, ...real];
      S.mon.err = '';
    } catch (e) {
      S.mon.sources = [];
      S.mon.err = `Tool-Container: ${e.message}`;
    } finally {
      S.mon.busy = false;
    }
    chooseSource();
    renderMonitor();
  }
  function toolLabel(t) {
    return { ghidra: 'Ghidra', imhex: 'ImHex', die: 'Detect It Easy', sandbox: 'Sandbox', x64dbg: 'x64dbg', procmon: 'Procmon', procexp: 'Process Explorer' }[t] || t;
  }

  function monitorError(e) {
    const msg = String((e && e.message) || e).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
    if (S.platform === 'macos' && /Failed to get sources/i.test(msg)) {
      return 'Keine Fensterliste: macOS braucht die Freigabe für Bildschirmaufnahme (danach die App neu starten).';
    }
    return `Fensterliste nicht verfügbar: ${msg}`;
  }

  // Which window of a tool to show: Ghidra has a project window and the CodeBrowser; the
  // CodeBrowser (or the window already on screen) is the one people mean.
  function rank(s) {
    let r = 0;
    if (s.id === S.mon.current) r += 4;
    if (s.kind === 'gui' && s.active) r += 5;
    if (/CodeBrowser/i.test(s.name)) r += 2;
    if (/Ghidra:\s|Project Window/i.test(s.name) && !/CodeBrowser/i.test(s.name)) r -= 1;
    return r;
  }
  function bestOf(tool) {
    const all = S.mon.sources.filter((s) => s.tool === tool);
    return all.sort((a, b) => rank(b) - rank(a))[0] || null;
  }

  // Manual choice (pin) wins: a thumbnail pins that exact window, a channel button the tool.
  // "Automatisch" follows the tool an agent works in, otherwise it stays where it is.
  function chooseSource() {
    const src = S.mon.sources;
    const pin = S.mon.pin;
    let want = null;
    if (pin) want = (pin.id && src.find((s) => s.id === pin.id)) || bestOf(pin.tool);
    if (!want && S.gui.running) {
      // the container is the truth: the agents' hooks bring their tool to the front there; a
      // dialog in front (not a tool window) keeps what is shown
      want = src.find((s) => s.kind === 'gui' && s.active) || src.find((s) => s.id === S.mon.current) || null;
      if (want && want.kind === 'gui') want = { ...want, active: true };   // nothing to raise
    }
    if (!want) {
      const lw = liveWindow() || focusWindow(S.focus);
      want = (lw && bestOf(lw)) || src.find((s) => s.id === S.mon.current) || bestOf('ghidra') || src[0] || null;
    }
    if (want && want.kind === 'gui' && !want.active) {
      want.active = true;
      call('gui_raise', { id: want.id }).catch(() => {});
    }
    const id = want ? want.id : null;
    if (id !== S.mon.current) {
      S.mon.current = id;
      attach(id);
    }
  }

  function choose(pin) {
    S.mon.pin = pin;
    S.mon.sig = '';
    // the hooks open files for the agents but leave the tool the person chose in front
    if (S.gui.running) {
      call('gui_pin', { tool: pin ? pin.tool : '' }).catch(() => {});
      if (pin && GUI_TOOLS.has(pin.tool) && !S.mon.sources.some((x) => x.kind === 'gui' && x.tool === pin.tool)) {
        call('show', { tool: pin.tool, file: '' }, 120000).then(() => pollSources()).catch((e) => toast(e.message, 'err'));
      }
    }
    chooseSource();
    renderMonitor();
  }

  async function attach(id) {
    const gen = (S.mon.gen = (S.mon.gen || 0) + 1);   // only the newest request may show its picture
    const v = $('#video');
    if (S.mon.stream) {
      S.mon.stream.getTracks().forEach((t) => t.stop());
      S.mon.stream = null;
    }
    v.srcObject = null;
    S.mon.capErr = '';
    const src = id && S.mon.sources.find((s) => s.id === id);
    $('#stage').classList.toggle('show-gui', !!(src && src.kind === 'gui'));
    if (!id) return;
    if (src && src.kind === 'gui') return;   // the container screen shows it (mountGui)
    if (kz.capture) {   // preview / tests: a canvas stream
      v.srcObject = kz.capture(id);
      v.play().catch(() => {});
      S.mon.stream = v.srcObject;
      return;
    }
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: false,
        video: { mandatory: { chromeMediaSource: 'desktop', chromeMediaSourceId: id, maxWidth: 2560, maxHeight: 1600, maxFrameRate: 20 } } });
      if (gen !== S.mon.gen) { stream.getTracks().forEach((t) => t.stop()); return; }
      S.mon.stream = stream;
      v.srcObject = stream;
      await v.play().catch(() => {});
      stream.getVideoTracks()[0].addEventListener('ended', () => {
        if (gen === S.mon.gen) { S.mon.current = null; S.mon.sig = ''; pollSources(); }
      });
    } catch (e) {
      if (gen !== S.mon.gen) return;
      S.mon.capErr = String(e.message || e);
      S.mon.sig = '';
      renderMonitor();
    }
  }

  // The monitor is redrawn on every window poll and focus event. Rebuilding buttons while the
  // pointer is on them swallowed clicks, so nothing is rebuilt unless what it shows changed,
  // and the buttons react on pointerdown (delegated, see wireMonitor).
  function renderMonitor() {
    const src = S.mon.sources;
    const cur = src.find((s) => s.id === S.mon.current);
    const lw = liveWindow();
    const f = cur && S.focus && focusWindow(S.focus) === cur.tool ? S.focus : null;
    const pin = S.mon.pin;
    const G = S.gui;
    const inGui = !!(cur && cur.kind === 'gui');
    const sig = JSON.stringify([src.map((s) => [s.id, s.name, s.tool, s.thumb ? s.thumb.length : 0]), S.mon.current, lw,
      pin, S.screen, S.platform, S.mon.err, S.mon.capErr, S.mon.docked, S.mon.dockErr, f && [f.tool, f.target, f.select, f.file],
      G.running, G.starting, G.line, G.err, G.image, G.state, S.big]);
    if (sig === S.mon.sig) return;
    S.mon.sig = sig;
    // channel buttons
    const ch = $('#channels');
    ch.textContent = '';
    ch.append(h('button', { class: pin ? '' : 'on', 'data-auto': '1', title: 'Folgt automatisch dem Tool, in dem ein Agent gerade arbeitet' }, 'Automatisch'));
    const seen = new Set();
    // with the container every tool has its channel, also before it opened (a click opens it)
    const chans = [...(G.running ? [...GUI_TOOLS].map((t) => ({ tool: t, label: toolLabel(t) })) : []), ...src];
    for (const s of chans) {
      if (seen.has(s.tool)) continue;
      seen.add(s.tool);
      ch.append(h('button', { class: `${pin && pin.tool === s.tool ? 'on' : ''} ${lw === s.tool ? 'live' : ''}`, 'data-tool': s.tool }, s.label));
    }
    // stage
    const stage = $('#stage');
    stage.classList.toggle('live', !!(cur && lw === cur.tool));
    const empty = $('#stageEmpty');
    empty.textContent = '';
    const access = S.screen;
    const guiOffer = () => {
      if (G.starting) return [h('p', { class: 'big', text: 'Tool-Container startet' }), h('p', { class: 'hint', text: G.line || '' })];
      if (G.state === 'no-docker') return [h('p', { class: 'hint', text: 'Für Ghidra, ImHex und Detect It Easy in der App muss Docker laufen.' })];
      return [h('p', { class: 'hint', text: G.image ? 'Ghidra, ImHex und Detect It Easy können direkt hier in der App laufen.'
        : 'Ghidra, ImHex und Detect It Easy können direkt hier in der App laufen. Beim ersten Mal lädt die App das fertige Paket herunter (rund 2 GB).' }),
      h('button', { class: 'btn small', 'data-gui-start': '1' }, G.image ? 'Tools in der App starten' : 'Tools in der App einrichten'),
      ...(G.err ? [h('p', { class: 'hint warn-text', text: G.err })] : [])];
    };
    if (!G.running && G.starting) {
      empty.append(...guiOffer());
      empty.hidden = false;
    } else if (!G.running && access && access !== 'granted' && S.platform === 'macos') {
      empty.append(h('p', { class: 'big', text: 'Live-Ansicht braucht die Berechtigung Bildschirmaufnahme' }),
        h('p', { text: 'macOS fragt beim ersten Mal. Danach die App einmal neu starten.' }),
        h('button', { class: 'btn small', onclick: () => kz.openScreenSettings() }, 'Systemeinstellungen öffnen'));
      empty.hidden = false;
    } else if (!cur && G.running) {
      empty.hidden = true;   // the container screen shows itself (Ghidra Live is still starting)
    } else if (!cur) {
      empty.append(h('p', { class: 'big', text: 'Kein Tool-Fenster offen' }),
        h('p', { text: S.platform === 'windows'
          ? 'Ghidra Live und die Sandbox mit Detect It Easy, ImHex, x64dbg und Procmon erscheinen hier, sobald ein Agent sie benutzt.'
          : 'Ghidra Live, ImHex und Detect It Easy erscheinen hier, sobald ein Agent sie benutzt.' }),
        ...(S.platform === 'windows' ? [h('button', { class: 'btn small', onclick: () => raise('sandbox') }, 'Sandbox öffnen')] : []),
        ...(!G.running ? guiOffer() : []));
      empty.hidden = false;
    } else if (S.mon.dockErr === 'access') {
      empty.append(h('p', { class: 'big', text: 'Zum Bedienen braucht die Kontrollzentrale die Freigabe Bedienungshilfen' }),
        h('p', { text: 'Systemeinstellungen > Datenschutz & Sicherheit > Bedienungshilfen: Kontrollzentrale einschalten. Danach wieder ins Bild klicken.' }),
        h('button', { class: 'btn small', onclick: () => kz.openAccessSettings() }, 'Bedienungshilfen öffnen'),
        h('button', { class: 'btn small', onclick: () => { S.mon.dockErr = ''; S.mon.sig = ''; renderMonitor(); } }, 'Zurück zum Bild'));
      empty.hidden = false;
    } else if (S.mon.capErr) {
      empty.append(h('p', { class: 'big', text: 'Dieses Fenster lässt sich gerade nicht zeigen' }),
        h('p', { class: 'hint warn-text', text: S.mon.capErr }));
      empty.hidden = false;
    } else {
      empty.hidden = true;
    }
    if (S.mon.err && !cur) empty.append(h('p', { class: 'hint warn-text', text: S.mon.err }));
    stage.classList.toggle('show-gui', G.running && (!cur || inGui));
    // caption
    const cap = $('#caption');
    cap.textContent = '';
    if (cur) {
      if (lw === cur.tool) cap.append(h('span', { class: 'onair', text: 'LIVE' }));
      cap.append(h('span', { class: 'src', text: cur.name }));
      if (inGui) {
        cap.append(h('span', { class: 'dock on', text: 'in der App', title: 'Läuft im Tool-Container: direkt hier mit Maus und Tastatur bedienen' }));
      } else if (kz.dock) {
        cap.append(S.mon.docked === cur.id
          ? h('span', { class: 'dock on', text: 'angedockt', title: 'Das echte Fenster liegt über diesem Bereich. Ein Klick hier holt es wieder nach vorn.' })
          : h('span', { class: 'dock', text: 'Klicken zum Bedienen' }));
      }
      if (f) {
        const bits = [];
        if (f.tool && f.tool !== cur.tool) bits.push(f.tool);
        if (f.target) bits.push(f.target);
        if (f.select) bits.push(`0x${Number(f.select[0]).toString(16)}–0x${Number(f.select[1]).toString(16)}`);
        if (f.file && !f.target) bits.push(f.file);
        if (bits.length) cap.append(h('span', { class: 'ctx', text: bits.join('  ') }));
      }
      cap.hidden = false;
    } else if (G.running) {
      cap.append(h('span', { class: 'src', text: 'Tool-Container' }), h('span', { class: 'ctx', text: 'Ghidra Live startet, ImHex und Detect It Easy öffnen sich mit dem ersten Aufruf' }));
      cap.hidden = false;
    } else cap.hidden = true;
    $('#btnRaise').disabled = !cur;
    $('#btnRaise').hidden = inGui;
    $('#btnUndock').hidden = !S.mon.docked || inGui;
    $('#btnGui').hidden = G.running || G.starting || G.state === 'no-docker' || !cur;
    $('#btnBig').classList.toggle('on', S.big);
    $('#btnBig').textContent = S.big ? 'Verkleinern' : 'Groß';
    // thumbnail strip: one per window, so two Ghidra windows can both be picked
    const strip = $('#strip');
    strip.textContent = '';
    for (const s of src) {
      // container windows have no picture of their own: their title says which one it is
      strip.append(h('button', { class: `thumb ${s.kind === 'gui' ? 'text' : ''} ${s.id === S.mon.current ? 'on' : ''} ${lw === s.tool ? 'live' : ''}`, title: s.name, 'data-id': s.id, 'data-tool': s.tool },
        s.kind === 'gui' ? null : s.thumb ? h('img', { src: s.thumb, alt: '' }) : h('div', { class: 'ph' }), h('span', { text: s.kind === 'gui' ? s.name : s.label })));
    }
    // in the container only a tool with several windows (Ghidra) needs the list
    const perTool = new Set(src.map((s) => s.tool));
    strip.hidden = src.length < 2 || (G.running && perTool.size === src.length);
  }

  // ---- docking: a click into the picture lays the real window over it (main: dock.js)
  function stageRect() {
    const r = $('#stage').getBoundingClientRect();
    return { x: r.left, y: r.top, width: r.width, height: r.height };
  }
  async function dockCurrent() {
    const cur = S.mon.sources.find((x) => x.id === S.mon.current);
    if (!cur || !kz.dock) return;
    const res = await kz.dock(cur.id, stageRect()).catch((e) => ({ ok: false, error: String(e.message || e) }));
    if (res.ok) {
      S.mon.docked = cur.id;
      S.mon.dockErr = '';
      S.mon.dockAt = JSON.stringify(stageRect());
    } else if (res.error === 'access') {
      S.mon.dockErr = 'access';
    } else if (res.error === 'automation') {
      toast('macOS hat die Steuerung von „System Events“ abgelehnt: Systemeinstellungen > Datenschutz & Sicherheit > Automation > Kontrollzentrale.', 'err');
    } else {
      toast(`Andocken: ${res.error}`, 'err');
    }
    S.mon.sig = '';
    renderMonitor();
  }
  async function undock() {
    S.mon.docked = null;
    S.mon.sig = '';
    renderMonitor();
    if (kz.dockRelease) await kz.dockRelease().catch(() => {});
  }
  // the monitor moves with splitters and window size: the docked window follows
  function followDock() {
    if (!S.mon.docked || !kz.dockFollow) return;
    const now = JSON.stringify(stageRect());
    if (now === S.mon.dockAt) return;
    S.mon.dockAt = now;
    kz.dockFollow(JSON.parse(now));
  }

  function wireMonitor() {
    $('#stage').addEventListener('pointerdown', (e) => {
      if (e.button !== 0 || e.target.closest('button, a')) return;
      if ($('#stage').classList.contains('show-gui')) return;   // the container takes the click itself
      if (!S.mon.sources.some((x) => x.id === S.mon.current)) return;
      e.preventDefault();
      dockCurrent();
    });
    $('#btnUndock').addEventListener('click', undock);
    $('#monitor').addEventListener('click', (e) => {
      if (e.target.closest('[data-gui-start]')) startGui();
    });
    $('#btnBig').addEventListener('click', () => {
      S.big = !S.big;
      document.body.classList.toggle('mon-big', S.big);
      S.mon.sig = '';
      renderMonitor();
    });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && S.big && !$('#stage').contains(document.activeElement)) $('#btnBig').click();
    });
    setInterval(followDock, 400);
    // pointerdown: a redraw between press and release cannot eat the choice
    $('#channels').addEventListener('pointerdown', (e) => {
      const b = e.target.closest('button');
      if (!b || e.button !== 0) return;
      e.preventDefault();
      choose(b.dataset.auto ? null : { tool: b.dataset.tool });
    });
    $('#strip').addEventListener('pointerdown', (e) => {
      const b = e.target.closest('button.thumb');
      if (!b || e.button !== 0) return;
      e.preventDefault();
      choose({ tool: b.dataset.tool, id: b.dataset.id });
    });
    $('#strip').addEventListener('dblclick', (e) => {
      const b = e.target.closest('button.thumb');
      if (b) raise(b.dataset.tool);
    });
    // keyboard: Enter / Space on a focused button
    for (const sel of ['#channels', '#strip']) {
      $(sel).addEventListener('keydown', (e) => {
        if (e.key !== 'Enter' && e.key !== ' ') return;
        const b = e.target.closest('button');
        if (!b) return;
        e.preventDefault();
        choose(b.dataset.auto ? null : b.dataset.id ? { tool: b.dataset.tool, id: b.dataset.id } : { tool: b.dataset.tool });
      });
    }
  }

  async function raise(tool) {
    try {
      const r = await call('show', { tool, file: '' }, 180000);
      if (r) toast(r);
    } catch (e) {
      toast(e.message, 'err');
    }
  }

  // ---------------------------------------------------------------- ARTEX console
  let webview = null;
  function consoleUrl() {
    return (S.settings.artexUrl || 'http://127.0.0.1:8787').replace(/\/+$/, '');
  }
  function mountConsole() {
    const wrap = $('#consoleWrap');
    if (webview) webview.remove();
    if (S.hello.demo || !window.kz.isElectron) {
      webview = h('div', { class: 'console-down', style: 'z-index:1' }, h('p', { class: 'down-title', text: 'ARTEX-Konsole' }),
        h('p', { class: 'down-text', text: 'In der App läuft hier die echte ARTEX-Konsole (eingebettet, angemeldet bleibt sie gespeichert). Diese Vorschau zeigt sie nicht.' }));
      wrap.append(webview);
      return;
    }
    webview = document.createElement('webview');
    webview.setAttribute('partition', 'persist:artex');
    webview.setAttribute('src', consoleUrl());
    webview.setAttribute('webpreferences', 'contextIsolation=yes,sandbox=yes');
    webview.addEventListener('did-navigate', updateUrl);
    webview.addEventListener('did-navigate-in-page', updateUrl);
    webview.addEventListener('did-fail-load', (e) => { if (e.errorCode !== -3) S.consoleFailed = true; renderConsoleDown(); });
    webview.addEventListener('did-finish-load', () => { S.consoleFailed = false; renderConsoleDown(); });
    wrap.append(webview);
  }
  function updateUrl() {
    let u = '';
    try { u = webview.getURL(); } catch { /* not ready */ }
    $('#consoleUrl').textContent = u.replace(/^https?:\/\//, '');
    const path = u.replace(consoleUrl(), '');
    $$('.console-tabs button').forEach((b) => {
      const p = b.dataset.page;
      const on = (p === 'dashboard' && path.startsWith('/dashboard')) || (p === 'task' && path.startsWith('/function/tasks/detail'))
        || (p === 'findings' && path.startsWith('/function/findings')) || (p === 'approvals' && path.startsWith('/system/intercept/approvals'))
        || (p === 'agents' && path.startsWith('/system/agents'));
      b.classList.toggle('on', on);
    });
  }
  function navigate(page, arg) {
    const paths = {
      dashboard: '/dashboard', task: S.taskId ? `/function/tasks/detail?id=${S.taskId}` : '/function/tasks',
      findings: '/function/findings', finding: `/function/findings/detail?id=${arg}`, approvals: '/system/intercept/approvals',
      agents: '/system/agents',
    };
    const url = consoleUrl() + (paths[page] || '/');
    if (webview && webview.loadURL) webview.loadURL(url).catch(() => {});
  }
  let lastArtexUp = null;
  function renderConsoleDown() {
    const a = part('artex');
    const up = a ? a.ok : null;
    const down = up === false;
    $('#consoleDown').hidden = !down;
    if (down) {
      const remote = S.settings.artexMode === 'remote';
      $('#downTitle').textContent = remote ? 'ARTEX auf dem anderen Rechner antwortet nicht' : 'ARTEX läuft nicht';
      $('#downText').textContent = remote
        ? `Keine Antwort von ${consoleUrl()}. Läuft der SSH-Tunnel? Die Adresse steht in den Einstellungen.`
        : 'Die Konsole erscheint hier, sobald ARTEX läuft. „Suite prüfen“ startet Docker, ARTEX, den Claude-Launcher, re-tools und Ghidra Live.';
      $('#btnDownCheck').hidden = remote;
    }
    if (up && lastArtexUp === false && webview && webview.reload) webview.reload();
    lastArtexUp = up;
  }

  // ---------------------------------------------------------------- status bar
  function renderStatusbar() {
    const bar = $('#statusbar');
    bar.textContent = '';
    const cell = (...k) => h('span', { class: 'cell' }, ...k);
    const remote = S.settings.artexMode === 'remote';
    const a = part('artex');
    bar.append(cell(h('span', { class: `state-dot ${a ? (a.ok ? 'ok' : 'err') : ''}` }), `ARTEX ${consoleUrl().replace(/^https?:\/\//, '')}${remote ? ', anderer Rechner' : ''}`));
    const ws = S.status && S.status.workspace;
    if (ws && ws.kind === 'sandbox') bar.append(cell(`Sandbox ${ws.open ? (ws.network ? `mit Netz${ws.network_until ? ` bis ${ws.network_until}` : ''}` : 'offline') : 'geschlossen'}`));
    bar.append(cell(S.settings.embedTools ? 'Tools im Monitor' : 'Tools kommen nach vorn'));
    const running = [...S.jobs.values()].filter((j) => j.state === 'running').length;
    if (running) bar.append(cell(`${running} ${running === 1 ? 'Analyse' : 'Analysen'} überwacht`));
    const st = S.llm;
    if (st && st.primary && st.primary.model) {
      bar.append(st.backup_active
        ? h('span', { class: 'cell backup', title: st.reason || '' }, h('span', { class: 'state-dot backup' }), `BACKUP aktiv: ${shortModel(((st.agents || []).find((a) => a.backup && a.recent) || {}).model_label || (st.backups[0] || {}).label)}${st.backup_agents && st.backup_agents.length ? ` (${st.backup_agents.join(', ')})` : ''}`)
        : cell(h('span', { class: 'state-dot ok' }), `Modell: ${shortModel(st.primary.label)}`));
    }
    if (!S.bridgeUp) bar.append(cell(h('span', { class: 'state-dot err' }), 'keine Verbindung zur Suite'));
    bar.append(cell(S.hello ? `re-env ${S.hello.root}` : ''));
  }

  // ---------------------------------------------------------------- new analysis
  const F = { targets: [], mode: 'static', web: 'passive', model: 'opus', effort: '', history: [] };

  function isUrlText(s) {
    return /^https?:\/\//i.test(s) || /^[a-z0-9.-]+\.[a-z]{2,}(:\d+)?(\/\S*)?$/i.test(s);
  }
  const FILE_EXT = /\.(exe|dll|sys|msi|apk|aab|ipa|dmg|pkg|so|dylib|elf|bin|jar|zip|7z|rar|py|pyc|js|wasm|img|iso|efi|appimage|deb|rpm|tar|gz|xz)$/i;

  async function addPaths(paths) {
    for (const p of paths) {
      if (!p || F.targets.some((t) => t.path === p)) continue;
      const t = { kind: 'pending', path: p, name: base(p) };
      F.targets.push(t);
      renderTargets();
      try {
        const info = await call('inspect', { path: p }, 120000);
        if (info.kind === 'folder') {
          F.targets.splice(F.targets.indexOf(t), 1);
          const files = info.entries || [];
          if (!files.length) toast(`${info.name}: keine Dateien darin.`, 'err');
          for (const f of files) if (!F.targets.some((x) => x.path === f.path)) F.targets.push({ kind: 'file', ...f });
          if (info.more) toast(`${info.name}: nur die ersten ${files.length} Dateien übernommen.`);
          if (files.length > 1) F.grouping = 'together';
        } else Object.assign(t, info);
      } catch (e) {
        Object.assign(t, { kind: 'missing', error: e.message });
      }
      renderTargets();
      refreshForm();
    }
  }

  function addLink(text) {
    let s = String(text || '').trim();
    if (!s) return;
    if (!/^https?:\/\//i.test(s)) s = `https://${s}`;
    let u;
    try { u = new URL(s); } catch { toast(`${text} ist kein Link.`, 'err'); return; }
    if (F.targets.some((t) => t.path === u.href)) return;
    const fileLike = FILE_EXT.test(u.pathname);
    F.targets.push({ kind: 'url', path: u.href, name: u.hostname, fileLike, blocked: BLOCKED.some((b) => u.hostname === b || u.hostname.endsWith(`.${b}`)) });
    renderTargets();
    refreshForm();
  }
  const BLOCKED = ['instagram.com', 'facebook.com', 'fbcdn.net', 'cdninstagram.com', 'meta.com', 'threads.net', 'whatsapp.com'];

  async function downloadTarget(t) {
    t.kind = 'pending';
    t.note = 'wird heruntergeladen …';
    renderTargets();
    try {
      const file = await kz.download(t.path);
      F.targets.splice(F.targets.indexOf(t), 1);
      await addPaths([file]);
      toast(`Heruntergeladen: ${base(file)}. Sie wird nicht ausgeführt, nur analysiert.`, 'ok');
    } catch (e) {
      t.kind = 'url';
      t.note = '';
      toast(`Download: ${e.message}`, 'err');
      renderTargets();
    }
  }

  function renderTargets() {
    const ul = $('#targetList');
    ul.textContent = '';
    for (const t of F.targets) {
      const kind = { file: 'Datei', url: 'Link', pending: '…', missing: 'fehlt', folder: 'Ordner' }[t.kind] || t.kind;
      let meta = '';
      let bad = false;
      if (t.kind === 'file') meta = `${bytes(t.size)}  sha256 ${String(t.sha256 || '').slice(0, 16)}`;
      if (t.kind === 'url') meta = t.blocked ? 'Dieser Dienst ist als Ziel gesperrt.' : t.fileLike ? 'Sieht nach einer Datei aus: herunterladen und als Datei analysieren, oder als Website.' : 'Website, Web-App oder API';
      if (t.kind === 'missing') { meta = t.error || 'Datei nicht gefunden'; bad = true; }
      if (t.kind === 'pending') meta = t.note || 'wird geprüft …';
      if (t.blocked) bad = true;
      const act = h('span', { class: 'tact' },
        t.kind === 'url' && t.fileLike && !t.blocked ? h('button', { type: 'button', class: 'btn small', onclick: () => downloadTarget(t) }, 'Herunterladen') : null,
        h('button', { type: 'button', class: 'icon-btn small', 'aria-label': `${t.name} entfernen`, onclick: () => { F.targets.splice(F.targets.indexOf(t), 1); renderTargets(); refreshForm(); } },
          icon('M5 5l10 10M15 5L5 15')));
      ul.append(h('li', { class: `target ${bad ? 'bad' : ''}`, title: t.path }, h('span', { class: 'kind', text: kind }), h('span', { class: 'tname', text: t.kind === 'url' ? t.path : t.name }), act, h('span', { class: 'tmeta', text: meta })));
    }
  }

  function seg(el, values, current, onPick) {
    el.textContent = '';
    for (const [v, l] of values) {
      el.append(h('button', { type: 'button', class: v === current ? 'on' : '', 'data-v': v, onclick: () => { onPick(v); } }, l));
    }
  }

  let historyFor = '';
  function refreshForm() {
    const files = F.targets.filter((t) => t.kind === 'file');
    const urls = F.targets.filter((t) => t.kind === 'url');
    $('#fsMode').hidden = !files.length && !!urls.length;
    $('#fsWeb').hidden = !urls.length;
    $('#fsOwn').hidden = !files.length && !!urls.length;
    seg($('#segMode'), [['static', 'Statisch'], ['dynamic', 'Dynamisch'], ['auto', 'Auto']], F.mode, (v) => { F.mode = v; refreshForm(); });
    seg($('#segWeb'), [['passive', 'Passiv'], ['active', 'Aktiv'], ['auto', 'Auto']], F.web, (v) => { F.web = v; refreshForm(); });
    const models = (S.hello && S.hello.models) || DEFAULT_MODELS;
    seg($('#segModel'), models.map((m) => [m.key, m.label]), F.model, (v) => { F.model = v; refreshForm(); });
    seg($('#segEffort'), [['', 'Standard'], ['low', 'low'], ['medium', 'medium'], ['high', 'high'], ['xhigh', 'xhigh'], ['max', 'max']], F.effort, (v) => { F.effort = v; refreshForm(); });
    $('#modeHint').textContent = MODE_HINT[F.mode];
    $('#webHint').textContent = WEB_HINT[F.web];
    $('#ownNet').hidden = !$('#own').checked || F.mode === 'static';
    // grouping
    const grp = $('#grouping');
    grp.hidden = files.length < 2;
    const sel = $('#mainSelect');
    const prevMain = sel.value;
    sel.textContent = '';
    const order = [...files].sort((a, b) => Number(/\.(exe|app|apk|dmg|msi|elf|bin)$/i.test(b.name)) - Number(/\.(exe|app|apk|dmg|msi|elf|bin)$/i.test(a.name)));
    for (const f of order) sel.append(h('option', { value: f.path, text: f.name }));
    if (files.some((f) => f.path === prevMain)) sel.value = prevMain;
    const grouping = ($('input[name=grouping]:checked') || {}).value || 'together';
    // history for the main file
    const main = files.length ? (grouping === 'together' ? sel.value || files[0].path : files[0].path) : '';
    if (main !== historyFor) {
      historyFor = main;
      F.history = [];
      $('#fsHistory').hidden = true;
      if (main && files.length && (grouping === 'together' || files.length === 1)) loadHistory(main);
    }
    // summary + start button
    const n = files.length ? (grouping === 'each' ? files.length : 1) : 0;
    const total = n + urls.filter((u) => !u.blocked).length;
    const modelLabel = (models.find((m) => m.key === F.model) || {}).label || F.model;
    const modeLabel = { static: 'statisch', dynamic: 'dynamisch', auto: 'auto' }[F.mode];
    const parts = [];
    if (n) parts.push(n === 1 ? `${grouping === 'together' && files.length > 1 ? `${base(main)} mit ${files.length - 1} weiteren Dateien` : base(files[0].path)}, ${modeLabel}` : `${n} Dateien einzeln, ${modeLabel}`);
    if (urls.length) parts.push(`${urls.length === 1 ? urls[0].name : `${urls.length} Websites`}, ${{ passive: 'passiv', active: 'aktiv', auto: 'auto' }[F.web]}`);
    $('#summary').textContent = total ? `${parts.join('; ')}. ${modelLabel}, Effort ${F.effort || 'Standard'}.` : 'Noch kein Ziel.';
    const btn = $('#btnStart');
    btn.textContent = total > 1 ? `${total} Analysen starten` : 'Analyse starten';
    const pending = F.targets.some((t) => t.kind === 'pending');
    const bad = F.targets.some((t) => t.kind === 'missing' || t.blocked);
    btn.disabled = !total || pending || bad || (urls.length > 0 && !$('#authorized').checked) || S.settings.artexMode === 'remote';
    $('#formError').hidden = true;
    if (S.settings.artexMode === 'remote') {
      $('#formError').textContent = 'Fernmodus: Analysen startest du auf dem Rechner, auf dem ARTEX läuft.';
      $('#formError').hidden = false;
    }
    const recent = S.preflightOk && Date.now() - S.preflightAt < 20 * 60 * 1000;
    if (!$('#skipCheck').dataset.touched) $('#skipCheck').checked = recent;
  }

  async function loadHistory(file) {
    try {
      const runs = await call('history', { file }, 120000);
      if (historyFor !== file) return;
      F.history = runs || [];
    } catch {
      F.history = [];
    }
    const ul = $('#historyList');
    ul.textContent = '';
    $('#fsHistory').hidden = !F.history.length;
    for (const r of F.history) {
      ul.append(h('li', {}, h('span', { class: 'hid', text: `#${r.id}` }), h('span', { text: `${r.same ? 'gleiche Datei' : `andere Version: ${r.file}`}, ${STATUS[r.status] || r.status}${r.findings != null ? `, ${r.findings} Findings` : ''}` })));
    }
  }

  function openNew(paths = [], links = []) {
    const d = $('#newDlg');
    if (!d.open) {
      F.targets = [];
      historyFor = '';
      $('#goal').value = '';
      $('#runName').value = '';
      $('#own').checked = false;
      $('#authorized').checked = false;
      $('#useHistory').checked = true;
      delete $('#skipCheck').dataset.touched;
      renderTargets();
      d.show();
    }
    refreshForm();
    if (paths.length) addPaths(paths);
    for (const l of links) addLink(l);
    setTimeout(() => (F.targets.length ? $('#goal') : $('#linkInput')).focus(), 50);
  }

  async function submitNew(e) {
    e.preventDefault();
    const files = F.targets.filter((t) => t.kind === 'file');
    const grouping = ($('input[name=grouping]:checked') || {}).value || 'together';
    const split = (s) => String(s || '').split(/[,\s]+/).map((x) => x.trim()).filter(Boolean);
    const spec = {
      targets: F.targets.filter((t) => t.kind === 'file' || t.kind === 'url').map((t) => ({ kind: t.kind, path: t.path, name: t.name })),
      grouping, main: files.length > 1 ? $('#mainSelect').value : (files[0] || {}).path,
      goal: $('#goal').value, mode: F.mode, web: F.web, model: F.model, effort: F.effort, name: $('#runName').value.trim(),
      own: $('#own').checked, scope: split($('#scope').value), autoApprove: $('#autoApprove').checked,
      history: $('#useHistory').checked, authorized: $('#authorized').checked, webScope: split($('#webScope').value),
      skipPreflight: $('#skipCheck').checked,
    };
    try {
      $('#btnStart').disabled = true;
      const started = await kz.start(spec);
      for (const j of started) S.jobs.set(j.id, { ...j });
      $('#newDlg').close();
      S.pinned = false;
      setTerm('jobs');
      toast(started.length === 1 ? `Analyse gestartet: ${started[0].label}. Die Konsole springt zum Lauf, sobald ARTEX ihn angelegt hat.` : `${started.length} Analysen gestartet.`, 'ok');
    } catch (err) {
      $('#formError').textContent = String(err.message || err).replace(/^Error invoking remote method '[^']+': (Error: )?/, '');
      $('#formError').hidden = false;
      $('#btnStart').disabled = false;
    }
  }

  // ---------------------------------------------------------------- drag & drop
  function droppedLinks(dt) {
    const out = [];
    const uri = dt.getData('text/uri-list');
    if (uri) out.push(...uri.split(/\r?\n/).filter((l) => l && !l.startsWith('#')));
    if (!out.length) {
      const txt = dt.getData('text/plain');
      if (txt) out.push(...txt.split(/\s+/).filter(isUrlText));
    }
    return out.filter((l) => !/^file:/i.test(l));
  }
  function dnd() {
    let depth = 0;
    const drop = $('#drop');
    const hasStuff = (e) => [...(e.dataTransfer.types || [])].some((t) => t === 'Files' || t === 'text/uri-list' || t === 'text/plain');
    window.addEventListener('dragenter', (e) => {
      if (!hasStuff(e)) return;
      e.preventDefault();
      depth++;
      if (!$('#newDlg').open) drop.hidden = false;
      else $('#targetsDrop').classList.add('over');
    });
    window.addEventListener('dragleave', () => {
      depth = Math.max(0, depth - 1);
      if (!depth) { drop.hidden = true; $('#targetsDrop').classList.remove('over'); }
    });
    window.addEventListener('dragover', (e) => { e.preventDefault(); e.dataTransfer.dropEffect = 'copy'; });
    window.addEventListener('drop', (e) => {
      e.preventDefault();
      depth = 0;
      drop.hidden = true;
      $('#targetsDrop').classList.remove('over');
      const paths = [...(e.dataTransfer.files || [])].map((f) => kz.pathOf(f)).filter(Boolean);
      const links = paths.length ? [] : droppedLinks(e.dataTransfer);
      if (!paths.length && !links.length) return;
      openNew(paths, links);
    });
  }

  // ---------------------------------------------------------------- settings
  function openSettings() {
    const d = $('#settingsDlg');
    const s = S.settings;
    $$('input[name=artexMode]').forEach((r) => { r.checked = r.value === (s.artexMode || 'local'); });
    $('#remoteUrl').value = s.remoteUrl || '';
    $('#remotePw').value = '';
    $('#remotePw').placeholder = s.hasRemotePassword ? 'gespeichert (leer lassen = unverändert)' : 'Passwort der ARTEX-Konsole dort';
    $('#remoteBox').hidden = (s.artexMode || 'local') !== 'remote';
    $('#embedTools').checked = s.embedTools !== false;
    const access = S.screen;
    $('#screenBox').hidden = !(S.platform === 'macos' && access !== 'granted');
    $('#screenText').textContent = `Bildschirmaufnahme: ${access === 'denied' ? 'abgelehnt' : 'noch nicht erlaubt'}. Ohne sie bleibt der Tool-Monitor leer.`;
    const facts = $('#facts');
    facts.textContent = '';
    const add = (k, v) => facts.append(h('dt', { text: k }), h('dd', { text: v || '–' }));
    add('re-env', S.hello.root);
    add('Python', (S.bridgeInfo && S.bridgeInfo.python) || '');
    add('ARTEX', consoleUrl());
    add('App', `${S.hello.version} (${S.platform})`);
    d.showModal();
  }
  async function saveSettings(e) {
    e.preventDefault();
    const patch = {
      artexMode: ($('input[name=artexMode]:checked') || {}).value || 'local',
      remoteUrl: $('#remoteUrl').value.trim(),
      embedTools: $('#embedTools').checked,
    };
    if ($('#remotePw').value) patch.remotePassword = $('#remotePw').value;
    S.settings = await kz.settings(patch);
    $('#settingsDlg').close();
    mountConsole();
    renderStatusbar();
    pollStatus();
  }

  // ---------------------------------------------------------------- events
  function wire() {
    wireMonitor();
    $('#btnNew').addEventListener('click', () => openNew());
    $('#btnCheck').addEventListener('click', runPreflight);
    $('#btnDownCheck').addEventListener('click', runPreflight);
    $('#btnSettings').addEventListener('click', openSettings);
    $('#taskBtn').addEventListener('click', openTaskMenu);
    document.addEventListener('click', (e) => { if (!e.target.closest('.task-switch')) closeTaskMenu(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape') closeTaskMenu();
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'n') { e.preventDefault(); openNew(); }
    });
    $$('[data-close]').forEach((b) => b.addEventListener('click', () => b.closest('dialog').close()));
    $('#newForm').addEventListener('submit', submitNew);
    $('#newDlg').addEventListener('keydown', (e) => { if (e.key === 'Escape') { e.preventDefault(); $('#newDlg').close(); } });
    $('#btnPickFiles').addEventListener('click', async () => addPaths(await kz.pick('files')));
    $('#btnPickFolder').addEventListener('click', async () => addPaths(await kz.pick('folder')));
    $('#btnAddLink').addEventListener('click', () => { addLink($('#linkInput').value); $('#linkInput').value = ''; });
    $('#linkInput').addEventListener('keydown', (e) => { if (e.key === 'Enter') { e.preventDefault(); $('#btnAddLink').click(); } });
    $('#linkInput').addEventListener('paste', (e) => {
      const t = e.clipboardData.getData('text');
      if (t && t.split(/\s+/).filter(isUrlText).length > 1) { e.preventDefault(); t.split(/\s+/).filter(isUrlText).forEach(addLink); }
    });
    for (const id of ['own', 'authorized', 'mainSelect']) $(`#${id}`).addEventListener('change', refreshForm);
    $$('input[name=grouping]').forEach((r) => r.addEventListener('change', refreshForm));
    $('#skipCheck').addEventListener('change', (e) => { e.target.dataset.touched = '1'; });
    $('#settingsForm').addEventListener('submit', saveSettings);
    $$('input[name=artexMode]').forEach((r) => r.addEventListener('change', () => { $('#remoteBox').hidden = r.value !== 'remote' || !r.checked; }));
    $('#btnScreen').addEventListener('click', () => kz.openScreenSettings());
    $$('[data-nav]').forEach((b) => b.addEventListener('click', () => {
      if (!webview || !webview.goBack) return;
      const a = b.dataset.nav;
      if (a === 'back' && webview.canGoBack()) webview.goBack();
      if (a === 'forward' && webview.canGoForward()) webview.goForward();
      if (a === 'reload') webview.reload();
    }));
    $$('.console-tabs button').forEach((b) => b.addEventListener('click', () => navigate(b.dataset.page)));
    $('#btnBrowser').addEventListener('click', () => {
      let u = consoleUrl();
      try { if (webview && webview.getURL) u = webview.getURL() || u; } catch { /* not ready */ }
      kz.openExternal(u);
    });
    $('#btnRaise').addEventListener('click', () => {
      const cur = S.mon.sources.find((s) => s.id === S.mon.current);
      if (cur) raise(cur.tool === 'sandbox' && S.focus && S.focus.window === 'sandbox' ? S.focus.tool : cur.tool);
    });
    $('#video').addEventListener('dblclick', () => $('#btnRaise').click());
    $('#termFilter').addEventListener('input', (e) => {
      S.filter = e.target.value.trim().toLowerCase();
      $$('#term .ln').forEach((el) => {
        const txt = el.textContent.toLowerCase();
        const runOk = !(S.term === 'agents' && S.run && el.dataset.run !== S.run);
        el.classList.toggle('hidden', !runOk || (S.filter && !txt.includes(S.filter)));
      });
    });
    $('#btnClear').addEventListener('click', () => { S.logs[S.term] = []; renderTerm(); });
    $('#term').addEventListener('scroll', (e) => { if (atBottom(e.target)) $('#btnJump').hidden = true; });
    $('#btnJump').addEventListener('click', () => { const t = $('#term'); t.scrollTop = t.scrollHeight; $('#btnJump').hidden = true; });

    kz.onBridgeState((s) => {
      S.bridgeUp = s.up;
      S.bridgeErr = s.error;
      if (s.up) {
        call('hello').then((x) => { S.bridgeInfo = x; S.hello.models = x.models; }).catch(() => {});
        pollStatus();
      }
      renderSuite();
    });
    kz.onEvent((e) => {
      if (e.event === 'gui') {   // tool container build / start output
        const line = String(e.line || '').trim();
        if (!line) return;
        S.gui.line = line.length > 140 ? `${line.slice(0, 140)} …` : line;
        addLines('jobs', [{ t: Date.now(), who: 'Tools', msg: line, kind: /error|fehlgeschlagen|failed/i.test(line) ? 'err' : '' }]);
        renderMonitor();
        return;
      }
      if (e.event === 'preflight' && S.preflight) {
        S.preflight.parts[e.name] = { state: e.state, detail: e.detail };
        renderSuite();
        if (e.state !== 'running') addLines('jobs', [{ t: Date.now(), who: 'Suite', msg: `${e.name}: ${e.detail}`, kind: e.state === 'ok' ? 'ok' : e.state === 'error' ? 'err' : 'warn' }]);
      }
    });
    kz.onLog(({ source, lines }) => {
      if (source === 'agents') {
        const runs = Object.fromEntries(S.runs.map((r) => [r.id, r]));
        const out = lines.map((l) => {
          const r = runs[l.run];
          const who = `${ROLE[(r && r.role) || 'agent'] || 'Agent'} ${String(l.run).slice(0, 6)}`;
          const kind = { tool: 'call', result: 'res', text: 'text', error: 'err', done: 'ok', sys: 'sys' }[l.kind] || '';
          return { t: l.t || Date.now(), who, msg: l.kind === 'tool' ? `› ${l.text}` : l.text, kind, run: l.run };
        });
        addLines('agents', out);
        const last = [...lines].reverse().find((l) => (l.kind === 'tool' || l.kind === 'text') && !l.old);
        if (last) {
          const r = runs[last.run];
          const who = `${ROLE[(r && r.role) || 'agent'] || 'Agent'}${r && r.task ? `, Task #${r.task}` : ''}`;
          if (last.kind === 'tool') pushNow({ t: Date.now(), tool: last.tool, rest: last.text.slice(last.tool.length).trim(), who, kind: 'tool' });
          else pushNow({ t: Date.now(), text: last.text, who, kind: 'text' });
        }
        return;
      }
      const parsed = lines.map((raw) => parseLine(source, raw));
      addLines(source, parsed);
      if (source === 'protokoll') {
        for (const l of parsed) if (l.kind === 'note') pushNow({ t: l.t, text: l.msg, who: 'Notiz im RE-Protokoll', kind: 'note' });
      }
    });
    kz.onRuns((list) => {
      S.runs = list;
      renderAgents();
    });
    kz.onFocus((f) => {
      S.focus = f;
      S.focusAt = Date.now();
      chooseSource();
      renderMonitor();
    });
    kz.onJob((j) => {
      const job = S.jobs.get(j.id) || { id: j.id, label: j.label };
      Object.assign(job, { state: j.state || job.state, label: j.label || job.label });
      if (j.task && !job.task) {
        job.task = j.task;
        S.pinned = false;
        selectTask(j.task, false);
        navigate('task');
        pollTasks();
      }
      S.jobs.set(j.id, job);
      if (j.line) addLines('jobs', [{ ...parseLine('jobs', j.line), who: job.label.slice(0, 22), kind: /^\d\d:\d\d:\d\d\s+\s*!!|refused|not found|failed|Fehler/.test(j.line) ? 'err' : /^\$/.test(j.line) ? 'sys' : /OK |started|ready|bereit/.test(j.line) ? 'ok' : '' }]);
      renderStatusbar();
      renderRun();
    });
    kz.onDownload((d) => {
      const t = F.targets.find((x) => x.path === d.url);
      if (t) { t.note = `wird heruntergeladen … ${bytes(d.got)}${d.total ? ` von ${bytes(d.total)}` : ''}`; renderTargetsThrottled(); }
    });
  }
  let rtTimer = null;
  function renderTargetsThrottled() {
    if (rtTimer) return;
    rtTimer = setTimeout(() => { rtTimer = null; renderTargets(); }, 200);
  }

  // ---------------------------------------------------------------- start
  async function init() {
    S.hello = await kz.hello();
    S.platform = S.hello.platform;
    S.settings = S.hello.settings || {};
    S.screen = S.hello.screen;
    document.body.classList.add(S.platform);
    $('#host').textContent = S.hello.host;
    applyLayout(layout());
    splitters();
    wire();
    dnd();
    renderTabs();
    renderTerm();
    renderNow();
    renderRun();
    renderFindings();
    renderSuite();
    renderMonitor();
    mountConsole();
    renderStatusbar();
    refreshForm();
    if (kz.ready) kz.ready(); // now the main process passes on what came in before we listened
    pollStatus();
    setInterval(pollStatus, 5000);
    setInterval(pollTasks, 8000);
    setTimeout(pollTasks, 1200);
    setInterval(pollTask, 4000);
    setInterval(pollModels, 10000);
    setTimeout(pollModels, 2500);
    setInterval(pollSources, 3000);
    setInterval(pollGui, 5000);
    pollGui().then(pollSources);
    setInterval(() => { renderNow(); if (S.focus) renderMonitor(); }, 5000);
    setInterval(async () => { if (S.platform === 'macos') { S.screen = await kz.screenAccess(); } }, 10000);
    // The first start: check the suite once, so everything is up without asking.
    if (S.hello.autoCheck !== false && !S.hello.demo) {
      const once = () => (S.bridgeUp ? runPreflight() : setTimeout(once, 1000));
      setTimeout(once, 1200);
    }
  }

  init().catch((e) => {
    document.body.append(h('pre', { style: 'position:fixed;inset:auto 0 0 0;color:#f0a59d;padding:10px;background:#000', text: `Start fehlgeschlagen: ${e.stack || e}` }));
  });
})();
