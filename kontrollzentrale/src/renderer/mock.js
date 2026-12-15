/* Preview and UI tests without Electron: a stand-in for window.kz with made-up data.
   Loaded before app.js; does nothing inside the real app (preload.js defines window.kz). */
(() => {
  if (window.kz) return;
  const params = new URLSearchParams(location.search);
  const scene = params.get('scene') || 'busy'; // busy | empty | down
  const platform = params.get('platform') || 'macos';
  const listeners = {};
  const on = (ch) => (fn) => { (listeners[ch] = listeners[ch] || []).push(fn); return () => {}; };
  const emit = (ch, p) => (listeners[ch] || []).forEach((f) => f(p));
  const now = Date.now();
  const busy = scene === 'busy';
  // tool container: gui=on (running), gui=image (built, not running), default: not set up
  const guiMode = params.get('gui') || 'off';
  // llm=backup: the second look finds ARTEX's failover at work for Main and Worker
  const llmMode = params.get('llm') || 'normal';
  let llmCalls = 0;
  function llmState() {
    llmCalls++;
    const DS = { model: 'aimlapi/deepseek-v4.1-flash-1214-uncensored', model_label: 'DeepSeek V4.1 Flash 1214 Uncensored', profile: 'AI/ML API - DeepSeek V4.1 Flash 1214 Uncensored - high' };
    const QW = { model: 'aimlapi/qwen4-35b-a3b-uncensored', model_label: 'Qwen4 35B A3B Uncensored', profile: 'AI/ML API - Qwen4 35B A3B Uncensored - high' };
    const t = Math.floor(Date.now() / 1000);
    const failed = llmMode === 'backup' && llmCalls > 1;
    const a = (key, label, m, ago, extra = {}) => ({ key, label, ...m, status: 'ok', t: t - ago, backup: m === QW, recent: ago < 600, ...extra });
    const agents = [a('main', 'Main', failed ? QW : DS, 20), a('planner', 'Planner', DS, 95), a('worker', 'Worker', failed ? QW : DS, 4), a('goals', 'Goals', DS, 3600), a('btw', 'Side Quests', DS, 400)];
    const on = agents.filter((x) => x.backup && x.recent);
    return { task: '6', pool: true, usage: true, blocked: failed, reason: failed ? 'AI/ML API nicht erreichbar (DNS, Internet weg?)' : undefined,
      primary: { model: DS.model, label: DS.model_label, profile: DS.profile, state: failed ? 'tripped' : 'ok', cooldown: failed ? 700 : 0 },
      backups: [{ model: QW.model, label: QW.model_label, state: 'ok' }], agents, backup_active: failed, backup_agents: on.map((x) => x.label),
      events: llmCalls === 2 && failed ? on.map((x) => ({ kind: 'backup', agent: x.label, model: x.model_label, t: x.t, reason: 'AI/ML API nicht erreichbar (DNS, Internet weg?)', text: `Backup springt ein: ${x.label} arbeitet mit ${x.model_label} statt DeepSeek V4.1 Flash 1214 Uncensored` })) : [] };
  }
  const gui = window.__gui = { running: guiMode === 'on', image: guiMode !== 'off', raised: [], pins: [], shown: [], active: 'gui:2' };
  const guiWindows = () => [
    { id: 'gui:1', name: 'Ghidra: Live', tool: 'ghidra' },
    { id: 'gui:2', name: 'CodeBrowser: Live:/spool.exe', tool: 'ghidra' },
    { id: 'gui:3', name: 'ImHex - spool.exe', tool: 'imhex' },
  ].map((w) => ({ ...w, active: w.id === gui.active }));

  const models = [{ key: 'opus', label: 'Opus 5.5' }, { key: 'sonnet', label: 'Sonnet 5.5' }, { key: 'mythos', label: 'Mythos 5.2' }, { key: 'haiku', label: 'Haiku 5.5' }];
  const tasks = busy ? [
    { id: '6', name: 'spool-0.2.3-beta.1_x64-setup.exe static analysis', status: 'running', goals_met: 3, goals_total: 7, findings: { critical: 0, high: 0, medium: 1, low: 3, info: 2 }, created: now / 1000 - 1500 },
    { id: '5', name: 'spool-0.2.2_x64-setup.exe static analysis', status: 'completed', goals_met: 7, goals_total: 7, findings: { low: 3, info: 4 }, created: now / 1000 - 86400 },
    { id: '4', name: 'spool-0.2.0 dynamic analysis', status: 'completed', goals_met: 6, goals_total: 6, findings: { low: 2, info: 3 }, created: now / 1000 - 2 * 86400 },
    { id: '3', name: 'spool-0.2.0 static analysis', status: 'paused', goals_met: 4, goals_total: 6, findings: { low: 2 }, created: now / 1000 - 3 * 86400 },
  ] : [];
  const task = {
    ...tasks[0], description: '', goal: '', sources: ['5', '4'], folder: '/Users/rudi/re-env/artex/data/tasks/6', folder_exists: true,
    items: [
      { id: 41, name: 'WebView2 remote debugging port enabled in release build', severity: 'medium' },
      { id: 40, name: 'No Control Flow Guard on spool.exe', severity: 'low' },
      { id: 39, name: 'Installer not Authenticode-signed', severity: 'low', inherited: true, source: '5' },
      { id: 38, name: 'Beta token encrypted with beta code (AES-GCM, key derived via PBKDF2)', severity: 'info' },
      { id: 37, name: 'Update endpoint uses HTTPS with pinned host', severity: 'info', inherited: true, source: '5' },
      { id: 36, name: 'Tauri IPC allowlist exposes fs scope to $APPDATA only', severity: 'low' },
    ],
    pending: [{ id: 9, target: 'releases.spool.app:443', reason: 'GET /latest.json: host not named in the program file' }],
    auto_approvals: [{ target: 'update.spool.app', decision: 'allowed', reason: 'named in program' }],
  };
  const parts = (up) => [
    { key: 'docker', name: 'Docker', ok: up },
    { key: 'artex', name: 'ARTEX', ok: up, detail: 'http://127.0.0.1:8787' },
    { key: 'launcher', name: 'Claude-Launcher', ok: up },
    { key: 're-tools', name: 're-tools', ok: true, detail: 'Selbsttest ok' },
    { key: 'ghidra', name: 'Ghidra Live', ok: up },
    ...(platform === 'windows' ? [{ key: 'workspace', name: 'Sandbox', ok: up, detail: up ? 'offline' : 'geschlossen' }] : []),
  ];
  const runs = busy ? [
    { id: 'r7c2e1a90b', role: 'worker', task: '6', slot: 'claude-3', model: 'claude-opus-5-5', effort: 'high', started: now - 260000, state: 'running', last: now, tools: 23, lastAction: 'ghidra-live.decompile_function  binary_name=spool.exe name=check_beta_token' },
    { id: 'r1f9d33c41', role: 'worker', task: '6', slot: 'claude-2', model: 'claude-opus-5-5', effort: 'high', started: now - 410000, state: 'running', last: now - 4000, tools: 31, lastAction: 're-tools.hexdump  path=spool.exe offset=1863680' },
    { id: 'r0a44be712', role: 'planner', task: '6', slot: 'claude-1', model: 'claude-opus-5-5', effort: 'high', started: now - 1400000, state: 'running', last: now - 20000, tools: 12, lastAction: 'Goal 4 (update and signing) is covered; dispatching worker for IPC surface.' },
    { id: 'r55d01f0e2', role: 'worker', task: '6', slot: 'claude-4', state: 'done', last: now - 500000, ended: now - 500000, tools: 18, lastAction: '' },
  ] : [];

  const t0 = (s) => new Date(now - s * 1000).toTimeString().slice(0, 8);
  const protokoll = busy ? [
    `${t0(640)}  # Aus früheren Läufen: Task #5 (gleiche Programmfamilie, 0.2.2) – 7 Findings, Notizen und Ghidra-Import übernommen.`,
    `${t0(610)}  > file_info({"path": "/Users/rudi/re-env/artex/data/tasks/6/spool-0.2.3-beta.1_x64-setup.exe"})`,
    `${t0(609)}    = PE32+ executable (GUI) x86-64, NSIS installer, 14.2 MB  [0.3s]`,
    `${t0(540)}  > detect_it_easy({"path": ".../tasks/6/spool.exe"})`,
    `${t0(538)}    = Compiler: Rust (1.83), Linker: MSVC 14.4, Packer: none  [1.9s]`,
    `${t0(420)}  > capa({"path": ".../tasks/6/spool.exe"})`,
    `${t0(398)}    = 41 capabilities: encrypt data using AES-GCM, derive key via PBKDF2, connect to HTTP server …  [22.4s]`,
    `${t0(300)}  # [Lauf #5] Beta-Token weiterhin AES-GCM, Schlüssel jetzt aus Beta-Code + Geräte-ID abgeleitet (neu in 0.2.3).`,
    `${t0(120)}  > strings({"path": ".../tasks/6/spool.exe", "min_len": 8})`,
    `${t0(119)}    = 18 211 strings; 6 URLs, 2 look like update endpoints  [0.8s]`,
    `${t0(40)}  > hexdump({"path": ".../tasks/6/spool.exe", "offset": 1863680, "length": 256})`,
    `${t0(40)}    = 001c7000  4d 5a 90 00 03 00 00 00 …  [0.0s]`,
    `${t0(12)}  # WebView2 startet mit --remote-debugging-port=9222 auch im Release-Build (Finding medium).`,
  ] : [];
  const launcher = busy ? [
    `2026-12-09 ${t0(1400)},112 [r0a44be712] planner task=6 intent=None -> Claude Code (claude-1, model claude-opus-5-5, effort high, profile 'Claude Code - Opus 5.5 - high')`,
    `2026-12-09 ${t0(410)},507 [r1f9d33c41] worker task=6 intent=14 -> Claude Code (claude-2, model claude-opus-5-5, effort high)`,
    `2026-12-09 ${t0(260)},993 [r7c2e1a90b] worker task=6 intent=15 -> Claude Code (claude-3, model claude-opus-5-5, effort high)`,
    `2026-12-09 ${t0(220)},001 approved automatically: update.spool.app (named in program, GET, 443)`,
  ] : [];
  const agentLines = busy ? [
    { run: 'r1f9d33c41', kind: 'tool', tool: 're-tools.strings', text: 're-tools.strings  path=spool.exe' },
    { run: 'r1f9d33c41', kind: 'result', text: '18 211 strings; 6 URLs …' },
    { run: 'r7c2e1a90b', kind: 'text', text: 'Looking at how the beta token is decrypted. check_beta_token calls the PBKDF2 wrapper with 210 000 iterations.' },
    { run: 'r7c2e1a90b', kind: 'tool', tool: 'ghidra-live.decompile_function', text: 'ghidra-live.decompile_function  binary_name=spool.exe name=check_beta_token' },
    { run: 'r7c2e1a90b', kind: 'result', text: 'bool check_beta_token(char *code) { uint8_t key[32]; pbkdf2_hmac_sha256(code, …' },
    { run: 'r0a44be712', kind: 'text', text: 'Goal 4 (update and signing) is covered; dispatching worker for IPC surface.' },
    { run: 'r1f9d33c41', kind: 'tool', tool: 're-tools.hexdump', text: 're-tools.hexdump  path=spool.exe offset=1863680 length=256' },
    { run: 'r1f9d33c41', kind: 'result', text: '001c7000  4d 5a 90 00 03 00 00 00 04 00 00 00 ff ff 00 00' },
    { run: 'r7c2e1a90b', kind: 'tool', tool: 'artex.report_finding', text: 'artex.report_finding  title=WebView2 remote debugging port enabled severity=medium' },
  ] : [];

  // ------------------------------------------------ fake capture (canvas)
  function drawTool(c, tool, frame) {
    const x = c.getContext('2d');
    const W = c.width, H = c.height;
    x.fillStyle = tool === 'ghidra' ? '#1e1f22' : '#1b1b1f';
    x.fillRect(0, 0, W, H);
    x.fillStyle = '#2b2d31';
    x.fillRect(0, 0, W, 26);
    x.fillStyle = '#9da3ad';
    x.font = '13px sans-serif';
    x.fillText(tool === 'ghidra' ? 'CodeBrowser: Live:/spool.exe' : tool === 'imhex' ? 'ImHex - spool.exe' : 'Detect It Easy v3.10', 12, 18);
    x.font = '12px monospace';
    if (tool === 'imhex') {
      for (let r = 0; r < 34; r++) {
        const y = 48 + r * 18;
        const off = (0x1c7000 + r * 16).toString(16).padStart(8, '0');
        x.fillStyle = '#6b7f99';
        x.fillText(off, 12, y);
        const sel = r >= 0 && r < 16;
        for (let b = 0; b < 16; b++) {
          const v = (r * 31 + b * 17 + 7) & 0xff;
          if (sel) { x.fillStyle = 'rgba(90,140,220,.35)'; x.fillRect(100 + b * 26 - 2, y - 12, 24, 16); }
          x.fillStyle = v === 0 ? '#5b616b' : '#d6dae0';
          x.fillText(v.toString(16).padStart(2, '0'), 100 + b * 26, y);
        }
      }
    } else if (tool === 'ghidra') {
      const code = ['bool check_beta_token(char *code)', '{', '  uint8_t key [32];', '  uint8_t nonce [12];', '  size_t n;', '', '  n = strlen(code);',
        '  pbkdf2_hmac_sha256(code, n, device_salt(), 0x10, 210000, key, 0x20);', '  if (!read_token_file(&blob)) {', '    return false;', '  }',
        '  memcpy(nonce, blob.data, 0xc);', '  return aes_gcm_open(key, nonce, blob.data + 0xc, blob.len - 0xc,', '                      &plain) == 0;', '}'];
      x.fillStyle = '#25272c';
      x.fillRect(0, 26, W * 0.42, H);
      for (let i = 0; i < 30; i++) {
        x.fillStyle = '#7f8794';
        x.fillText(`14001${(0x2a40 + i * 4).toString(16)}`, 10, 50 + i * 18);
        x.fillStyle = '#c7a86b';
        x.fillText(['MOV', 'LEA', 'CALL', 'TEST', 'JZ', 'XOR', 'PUSH'][i % 7], 110, 50 + i * 18);
      }
      code.forEach((l, i) => {
        x.fillStyle = i === 7 ? '#e7c07b' : '#cfd6df';
        if (i === 7) { x.fillStyle = 'rgba(240,168,48,.18)'; x.fillRect(W * 0.42 + 6, 36 + i * 20, W * 0.56, 19); x.fillStyle = '#f3d9a6'; }
        x.fillText(l, W * 0.42 + 14, 50 + i * 20);
      });
    } else {
      x.fillStyle = '#cfd6df';
      ['PE64', 'Compiler: Rust (1.83)', 'Linker: Microsoft Linker (14.40)', 'Installer: Nullsoft Scriptable Install System (3.10)', 'Packer: –', 'Entropy: 6.21 (not packed)'].forEach((l, i) => x.fillText(l, 20, 60 + i * 24));
    }
    x.fillStyle = 'rgba(255,255,255,.03)';
    x.fillRect(0, (frame * 3) % H, W, 2);
  }
  const canvases = {};
  function canvasFor(tool) {
    if (!canvases[tool]) {
      const c = document.createElement('canvas');
      c.width = 1280; c.height = 760;
      let f = 0;
      drawTool(c, tool, f);
      setInterval(() => drawTool(c, tool, ++f), 200);
      canvases[tool] = c;
    }
    return canvases[tool];
  }
  const sources = busy ? [
    { id: 'window:5', name: 'Ghidra: Live', tool: 'ghidra', label: 'Ghidra' },   // the project window comes first on macOS
    { id: 'window:1', name: 'CodeBrowser: Live:/spool.exe', tool: 'ghidra', label: 'Ghidra' },
    ...(platform === 'windows' ? [{ id: 'window:4', name: 'Windows Sandbox', tool: 'sandbox', label: 'Sandbox' }] : [
      { id: 'window:2', name: 'ImHex - spool.exe', tool: 'imhex', label: 'ImHex' },
      { id: 'window:3', name: 'Detect It Easy v3.10', tool: 'die', label: 'Detect It Easy' }]),
  ] : [];

  window.kz = {
    hello: async () => ({ platform, host: platform === 'windows' ? 'DESKTOP-VXCD6YT' : 'rudis-MacBook-Pro', version: '1.0.0', root: platform === 'windows' ? 'C:\\Users\\rudi\\re-env' : '/Users/rudi/re-env', demo: true,
      settings: { artexMode: 'local', embedTools: true, layout: { left: 292, right: 0.36, monitor: 0.56 }, artexUrl: 'http://127.0.0.1:8787' }, screen: 'granted', models }),
    bridge: async (cmd, args) => {
      await new Promise((r) => setTimeout(r, 60));
      if (cmd === 'status') return { parts: parts(scene !== 'down'), workspace: platform === 'windows' ? { kind: 'sandbox', open: scene !== 'down', network: false } : { kind: 'macos' }, runs: runs.filter((r) => r.state === 'running').map((r) => ({ run_id: r.id })) };
      if (cmd === 'llm') return llmState();
      if (cmd === 'tasks') return tasks;
      if (cmd === 'task') return args.id === '6' ? task : { ...tasks.find((t) => t.id === args.id), items: [], pending: [] };
      if (cmd === 'hello') return { python: '/Users/rudi/re-env/venv/bin/python', models };
      if (cmd === 'history') return [{ id: '5', same: false, file: 'spool-0.2.2_x64-setup.exe', status: 'completed', findings: 7 }, { id: '4', same: false, file: 'spool-0.2.0_x64-setup.exe', status: 'completed', findings: 5 }];
      if (cmd === 'inspect') {
        const p = args.path;
        if (/\/$|folder/i.test(p)) return { kind: 'folder', name: 'spool', entries: [{ path: `${p}/spool.exe`, name: 'spool.exe', size: 9123456, sha256: 'ab12cd34ef56ab12cd34' }, { path: `${p}/WebView2Loader.dll`, name: 'WebView2Loader.dll', size: 160123, sha256: '99aa88bb77cc66dd55ee' }] };
        return { kind: 'file', path: p, name: p.split(/[\\/]/).pop(), size: 14893312, sha256: '3f9a0c1b7d2e4f60a1b2c3d4e5f60718', program: 'spool' };
      }
      if (cmd === 'preflight') return { ok: true };
      if (cmd === 'show') { gui.shown.push(args.tool); return 'in front'; }
      if (cmd === 'gui_status') return { state: gui.running ? 'running' : gui.image ? 'exited' : 'missing', running: gui.running, image: gui.image, outdated: false, url: 'about:blank', mcp: gui.running };
      if (cmd === 'gui_windows') return gui.running ? guiWindows() : [];
      if (cmd === 'gui_raise') { gui.raised.push(args.id); gui.active = args.id; return 'vorn'; }
      if (cmd === 'gui_pin') { gui.pins.push(args.tool); return args.tool || 'automatisch'; }
      if (cmd === 'gui_start') {
        for (const line of ['#1 [internal] load build definition from Dockerfile', '#9 [6/9] RUN fetch_release.py WerWolv/ImHex', 'gestartet: http://127.0.0.1:6080/kz.html']) {
          emit('event', { event: 'gui', line });
          await new Promise((r) => setTimeout(r, 150));
        }
        gui.running = true; gui.image = true;
        return 'gestartet';
      }
      return null;
    },
    start: async (spec) => (spec.targets || []).map((t, i) => ({ id: String(i + 1), label: t.name, state: 'running' })),
    stopJob: async () => true,
    download: async (url) => `/Users/rudi/re-env/downloads/2026-12-09/${url.split('/').pop()}`,
    sources: async () => sources.map((s) => ({ ...s, thumb: canvasFor(s.tool === 'sandbox' ? 'die' : s.tool).toDataURL('image/jpeg', 0.6) })),
    dock: async (id, stage) => { window.__dock = { id, stage, follows: 0 }; return { ok: true }; },
    dockFollow: async (stage) => { if (window.__dock) { window.__dock.stage = stage; window.__dock.follows++; } return true; },
    dockRelease: async () => { window.__dock = null; return { ok: true }; },
    openAccessSettings: async () => true,
    capture: (id) => canvasFor((sources.find((s) => s.id === id) || {}).tool || 'ghidra').captureStream(10),
    screenAccess: async () => 'granted',
    openScreenSettings: async () => {},
    pick: async () => ['/Users/rudi/Downloads/spool-0.2.3-beta.1_x64-setup.exe'],
    openPath: async () => '',
    openExternal: async () => true,
    settings: async (patch) => ({ artexMode: 'local', embedTools: true, artexUrl: 'http://127.0.0.1:8787', ...(patch || {}) }),
    pathOf: (f) => f.path || `/Users/rudi/Downloads/${f.name}`,
    onEvent: on('event'), onBridgeState: on('bridge'), onLog: on('log'), onRuns: on('runs'), onFocus: on('focus'), onJob: on('job'), onDownload: on('download'),
    _emit: emit,
  };

  // feed the panes once the page has wired its listeners
  setTimeout(() => {
    emit('bridge', { up: scene !== 'none' });
    emit('runs', runs);
    if (protokoll.length) emit('log', { source: 'protokoll', lines: protokoll });
    if (launcher.length) emit('log', { source: 'launcher', lines: launcher });
    if (agentLines.length) emit('log', { source: 'agents', lines: agentLines });
    if (busy) emit('focus', { tool: 'ghidra', window: 'ghidra', file: 'spool.exe', target: 'check_beta_token', t: Date.now() });
  }, 300);
})();
