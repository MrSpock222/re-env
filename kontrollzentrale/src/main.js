// Kontrollzentrale: one window for the whole reverse-engineering suite.
// Main process: window, ARTEX console (webview), the Python bridge to the suite, the log
// tails, the analyses it starts through re_start.py, and window capture of the tools.
const { app, BrowserWindow, ipcMain, desktopCapturer, shell, dialog, systemPreferences, net,
  safeStorage, Menu, screen } = require('electron');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawn } = require('child_process');
const readline = require('readline');

const P = require('./paths');
const { Bridge } = require('./bridge');
const { FileTail, RunsWatcher, focusEvents, protokollTool } = require('./tails');
const { classify, label: toolName, windowFor } = require('./windows');
const { buildJobs, taskFromLine, isUrl } = require('./jobs');
const { Dock, screenRect } = require('./dock');

const PLATFORM = P.WIN ? 'windows' : P.MAC ? 'macos' : 'linux';
const DEMO = process.env.KZ_DEMO === '1'; // tests: no Python, no suite
// tests on a machine where the real app runs: own settings and own single-instance lock
if (process.env.KZ_USER_DATA) app.setPath('userData', process.env.KZ_USER_DATA);
// Window capture of occluded windows on Windows goes through Windows.Graphics.Capture.
app.commandLine.appendSwitch('enable-features', 'AllowWgcWindowCapturer,AllowWgcScreenCapturer');

let win = null;
let bridge = null;
let dock = null;
let dockStage = null; // monitor rectangle (page CSS px) the docked window covers
let settings = {};
const jobs = new Map(); // id -> {proc, label, task, lines}
let jobSeq = 0;
const timers = [];

// ---------------------------------------------------------------- settings
const settingsFile = () => path.join(app.getPath('userData'), 'settings.json');
const DEFAULTS = {
  artexMode: 'local', // local | remote
  remoteUrl: 'http://127.0.0.1:8788',
  remotePassword: '', // encrypted with safeStorage
  embedTools: true, // tools stay behind the app, the monitor shows them
  layout: { left: 292, right: 0.36, monitor: 0.56 },
  bounds: null,
};
function loadSettings() {
  try {
    settings = { ...DEFAULTS, ...JSON.parse(fs.readFileSync(settingsFile(), 'utf8')) };
  } catch {
    settings = { ...DEFAULTS };
  }
}
function saveSettings() {
  try {
    fs.mkdirSync(path.dirname(settingsFile()), { recursive: true });
    fs.writeFileSync(settingsFile(), JSON.stringify(settings, null, 1));
  } catch { /* read-only profile: keep in memory */ }
}
function artexUrl() {
  if (settings.artexMode === 'remote' && /^https?:\/\//.test(settings.remoteUrl || '')) return settings.remoteUrl.replace(/\/+$/, '');
  return (process.env.ARTEX_URL || 'http://127.0.0.1:8787').replace(/\/+$/, '');
}
function remotePassword() {
  if (!settings.remotePassword) return '';
  try {
    return safeStorage.decryptString(Buffer.from(settings.remotePassword, 'base64'));
  } catch {
    return '';
  }
}
function publicSettings() {
  const { remotePassword: pw, ...rest } = settings;
  return { ...rest, hasRemotePassword: !!pw, artexUrl: artexUrl() };
}

// ---------------------------------------------------------------- helpers
// Until the page has subscribed (kz:ready), messages wait here: the first log backlog and
// the first bridge state come in before the renderer listens and would otherwise be lost.
let rendererReady = false;
let queued = [];
function send(channel, payload) {
  if (!win || win.isDestroyed()) return;
  if (!rendererReady) {
    queued.push([channel, payload]);
    if (queued.length > 4000) queued.splice(0, queued.length - 4000);
    return;
  }
  win.webContents.send(channel, payload);
}
function flushQueued() {
  rendererReady = true;
  const q = queued;
  queued = [];
  for (const [c, p] of q) send(c, p);
}

function startBridge() {
  if (bridge) bridge.stop();
  if (DEMO) return;
  const env = { ARTEX_URL: artexUrl() };
  const pw = settings.artexMode === 'remote' ? remotePassword() : '';
  if (pw) env.ARTEX_PASSWORD = pw;
  const fallbackDir = app.isPackaged ? process.resourcesPath : path.join(__dirname, '..', '..');
  bridge = new Bridge({ python: P.python(), script: P.bridgeScript(fallbackDir), env });
  bridge.on('state', (s) => send('kz:bridge-state', s));
  bridge.on('event', (e) => send('kz:event', e));
  bridge.start();
}

// ---------------------------------------------------------------- logs
function startTails() {
  const p = P.paths();
  const sources = [
    ['protokoll', p.protokoll],
    ['launcher', p.launcherLog],
    ['follow', p.followLog],
  ];
  for (const [key, file] of sources) {
    const t = new FileTail(file);
    t.on('lines', (lines) => {
      send('kz:log', { source: key, lines });
      if (key === 'protokoll') {
        const tool = lines.map(protokollTool).filter(Boolean).pop();
        if (tool) send('kz:focus', { tool, window: windowFor(tool, PLATFORM), t: Date.now(), from: 'protokoll' });
      }
    });
    timers.push(setInterval(() => t.poll(), 700));
    setTimeout(() => t.poll(), 50);
  }
  const focus = new FileTail(p.focusLog, { backlog: 2048 });
  let first = true;
  focus.on('lines', (lines) => {
    const evs = focusEvents(lines);
    if (first) { first = false; evs.splice(0, Math.max(0, evs.length - 1)); }
    for (const e of evs) send('kz:focus', { ...e, window: windowFor(e.tool, PLATFORM) });
  });
  timers.push(setInterval(() => focus.poll(), 500));
  const runs = new RunsWatcher(p.runs);
  runs.on('lines', (lines) => send('kz:log', { source: 'agents', lines }));
  runs.on('runs', (list) => send('kz:runs', list));
  timers.push(setInterval(() => runs.poll(), 1500));
  setTimeout(() => runs.poll(), 100);
}

// While the app runs it shows the tools itself: the hooks then open them without pulling
// them in front of the app (workspace.py / re-focus.sh read this file's age).
function embedMark() {
  const f = P.paths().embedMark;
  if (settings.embedTools && !DEMO) {
    try {
      fs.writeFileSync(f, JSON.stringify({ pid: process.pid, t: Date.now() }));
    } catch { /* suite not installed */ }
  } else {
    fs.rm(f, { force: true }, () => {});
  }
}

// ---------------------------------------------------------------- analyses
function startJobs(spec) {
  const list = buildJobs(spec);
  const py = P.python();
  const script = P.paths().reStart;
  if (!DEMO && !fs.existsSync(script)) throw new Error(`${script} fehlt: re-env-Installer ausführen.`);
  const started = [];
  for (const j of list) {
    const id = String(++jobSeq);
    const job = { id, label: j.label, target: j.target, task: null, state: 'running', started: Date.now() };
    jobs.set(id, job);
    started.push({ ...job });
    const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1', RE_ENV_KZ: '1', ARTEX_URL: artexUrl() };
    const cmd = DEMO ? [process.execPath, ['-e', 'console.log("demo")']] : [py, ['-u', script, ...j.args]];
    let proc;
    try {
      proc = spawn(cmd[0], cmd[1], { env, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'], cwd: P.root() });
    } catch (e) {
      job.state = 'failed';
      send('kz:job', { ...job, line: `Start fehlgeschlagen: ${e.message}` });
      continue;
    }
    job.proc = proc;
    send('kz:job', { id, label: job.label, state: 'running', line: `$ re_start ${j.args.map((a) => (/\s/.test(a) ? JSON.stringify(a) : a)).join(' ')}` });
    const onLine = (line) => {
      const tid = taskFromLine(line);
      if (tid && !job.task) {
        job.task = tid;
        send('kz:job', { id, label: job.label, state: job.state, task: tid });
      }
      if (line.startsWith('@kz ')) return;
      send('kz:job', { id, label: job.label, state: job.state, line });
    };
    readline.createInterface({ input: proc.stdout }).on('line', onLine);
    readline.createInterface({ input: proc.stderr }).on('line', onLine);
    proc.on('error', (e) => onLine(`Fehler: ${e.message}`));
    proc.on('exit', (code) => {
      job.state = code === 0 ? 'done' : job.state === 'stopped' ? 'stopped' : 'failed';
      job.proc = null;
      send('kz:job', { id, label: job.label, state: job.state, task: job.task, line: `(beendet, Code ${code})` });
    });
  }
  return started;
}

// ---------------------------------------------------------------- downloads (links to files)
function download(url) {
  return new Promise((resolve, reject) => {
    if (!isUrl(url)) return reject(new Error('nur http(s)-Links'));
    const u = new URL(url);
    const name = decodeURIComponent(u.pathname.split('/').pop() || 'download').replace(/[^\w.\-+() ]/g, '_') || 'download';
    const dir = path.join(P.paths().downloads, new Date().toISOString().slice(0, 10));
    fs.mkdirSync(dir, { recursive: true });
    let file = path.join(dir, name);
    for (let i = 2; fs.existsSync(file); i++) file = path.join(dir, `${path.parse(name).name}-${i}${path.parse(name).ext}`);
    const req = net.request({ url, redirect: 'follow' });
    req.on('response', (res) => {
      if (res.statusCode >= 400) return reject(new Error(`HTTP ${res.statusCode}`));
      const total = Number(res.headers['content-length'] || 0);
      let got = 0;
      const out = fs.createWriteStream(file);
      res.on('data', (chunk) => {
        got += chunk.length;
        if (got > 4 * 1024 ** 3) {
          req.abort();
          out.destroy();
          fs.rm(file, { force: true }, () => {});
          reject(new Error('größer als 4 GB'));
          return;
        }
        out.write(chunk);
        send('kz:download', { url, got, total });
      });
      res.on('end', () => out.end(() => resolve(file)));
      res.on('error', reject);
    });
    req.on('error', reject);
    req.end();
  });
}

// ---------------------------------------------------------------- window capture
async function sources(withThumbs = true) {
  const list = await desktopCapturer.getSources({
    types: ['window'],
    thumbnailSize: withThumbs ? { width: 360, height: 225 } : { width: 0, height: 0 },
    fetchWindowIcons: false,
  });
  const own = win ? win.getMediaSourceId() : '';
  return list
    .filter((s) => s.id !== own)
    .map((s) => ({ id: s.id, name: s.name, tool: classify(s.name), thumb: withThumbs && !s.thumbnail.isEmpty() ? s.thumbnail.toDataURL() : '' }))
    .filter((s) => s.tool)
    .map((s) => ({ ...s, label: toolName(s.tool) }));
}

function screenAccess() {
  if (!P.MAC) return 'granted';
  try {
    return systemPreferences.getMediaAccessStatus('screen');
  } catch {
    return 'unknown';
  }
}

// ---------------------------------------------------------------- IPC
function ipc() {
  ipcMain.handle('kz:ready', () => { setImmediate(flushQueued); return true; });
  ipcMain.handle('kz:hello', async () => ({
    platform: PLATFORM, host: os.hostname(), version: app.getVersion(), root: P.root(), demo: DEMO,
    settings: publicSettings(), screen: screenAccess(), autoCheck: process.env.KZ_NO_AUTOCHECK !== '1',
  }));
  ipcMain.handle('kz:bridge', (_e, cmd, args, timeout) => {
    if (DEMO) return Promise.reject(new Error('Demo-Modus'));
    if (!bridge) return Promise.reject(new Error('Brücke läuft nicht'));
    return bridge.call(String(cmd), args || {}, timeout || 60000);
  });
  ipcMain.handle('kz:start', (_e, spec) => startJobs(spec));
  ipcMain.handle('kz:job-stop', (_e, id) => {
    const j = jobs.get(String(id));
    if (j && j.proc) {
      j.state = 'stopped';
      j.proc.kill();
    }
    return true;
  });
  ipcMain.handle('kz:download', (_e, url) => download(String(url)));
  ipcMain.handle('kz:sources', (_e, thumbs) => sources(thumbs !== false));
  ipcMain.handle('kz:screen-access', () => screenAccess());
  // after the suite check started Ghidra Live, the sandbox, ...: the app comes back to the front
  ipcMain.handle('kz:focus-self', () => {
    if (!win || win.isDestroyed()) return false;
    if (win.isMinimized()) win.restore();
    if (P.MAC) app.focus({ steal: true });
    win.moveTop();
    win.focus();
    return true;
  });
  // docking a real tool window over the monitor (see dock.js)
  ipcMain.handle('kz:dock', async (_e, sourceId, stage) => {
    if (!dock.supported()) return { ok: false, error: 'Andocken gibt es nur auf macOS und Windows.' };
    if (P.MAC && !systemPreferences.isTrustedAccessibilityClient(false)) {
      systemPreferences.isTrustedAccessibilityClient(true); // macOS shows its dialog once
      return { ok: false, error: 'access' };
    }
    dockStage = stage;
    return dock.dock(String(sourceId), screenRect(win.getContentBounds(), stage));
  });
  ipcMain.handle('kz:dock-follow', (_e, stage) => {
    dockStage = stage;
    if (dock.docked) dock.follow(screenRect(win.getContentBounds(), stage));
    return true;
  });
  ipcMain.handle('kz:dock-release', () => { dockStage = null; return dock.release(); });
  ipcMain.handle('kz:dock-state', () => dock.state());
  ipcMain.handle('kz:open-access-settings', () => shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility'));
  ipcMain.handle('kz:open-screen-settings', () => shell.openExternal('x-apple.systempreferences:com.apple.preference.security?Privacy_ScreenCapture'));
  ipcMain.handle('kz:pick', async (_e, kind) => {
    const r = await dialog.showOpenDialog(win, {
      title: kind === 'folder' ? 'Ordner wählen' : 'Dateien wählen',
      properties: kind === 'folder' ? ['openDirectory'] : ['openFile', 'multiSelections', 'treatPackageAsDirectory'],
    });
    return r.canceled ? [] : r.filePaths;
  });
  ipcMain.handle('kz:open-path', (_e, p) => {
    const s = String(p || '');
    if (!s || !fs.existsSync(s)) return 'nicht vorhanden';
    return shell.openPath(s);
  });
  ipcMain.handle('kz:open-external', (_e, url) => (isUrl(url) ? shell.openExternal(String(url)) : false));
  ipcMain.handle('kz:settings', (_e, patch) => {
    if (patch && typeof patch === 'object') {
      const before = artexUrl() + settings.artexMode;
      for (const k of ['artexMode', 'remoteUrl', 'embedTools', 'layout']) if (k in patch) settings[k] = patch[k];
      if (typeof patch.remotePassword === 'string') {
        settings.remotePassword = patch.remotePassword && safeStorage.isEncryptionAvailable()
          ? safeStorage.encryptString(patch.remotePassword).toString('base64') : '';
      }
      saveSettings();
      embedMark();
      if (before !== artexUrl() + settings.artexMode || typeof patch.remotePassword === 'string') startBridge();
    }
    return publicSettings();
  });
}

// ---------------------------------------------------------------- window
// the tool container's screen (re_gui.py, noVNC on 127.0.0.1) is the only page besides ARTEX
function guiUrl() {
  return `http://127.0.0.1:${process.env.RE_GUI_PORT || 6080}/`;
}
function viewAllowed(url) {
  return url.startsWith(artexUrl() + '/') || url === artexUrl() || url.startsWith(guiUrl());
}

function guardWebviews() {
  app.on('web-contents-created', (_e, contents) => {
    contents.on('will-attach-webview', (ev, prefs, params) => {
      delete prefs.preload;
      prefs.nodeIntegration = false;
      prefs.contextIsolation = true;
      prefs.sandbox = true;
      const ok = DEMO ? params.src.startsWith('file:') || params.src.startsWith('about:') : viewAllowed(params.src);
      if (!ok) ev.preventDefault();
    });
    if (contents.getType() === 'webview') {
      contents.setWindowOpenHandler(({ url }) => {
        if (viewAllowed(url)) contents.loadURL(url);
        else if (isUrl(url)) shell.openExternal(url);
        return { action: 'deny' };
      });
      contents.on('will-navigate', (ev, url) => {
        if (!viewAllowed(url) && !url.startsWith('about:')) {
          ev.preventDefault();
          if (isUrl(url)) shell.openExternal(url);
        }
      });
    }
    // the app window itself never navigates away (a file dropped outside the drop zone)
    if (contents.getType() === 'window') {
      contents.on('will-navigate', (ev) => ev.preventDefault());
      contents.setWindowOpenHandler(() => ({ action: 'deny' }));
    }
  });
}

function createWindow() {
  const b = settings.bounds || {};
  win = new BrowserWindow({
    width: b.width || 1680, height: b.height || 1020, x: b.x, y: b.y,
    minWidth: 1080, minHeight: 680, backgroundColor: '#161b21', show: false,
    title: 'Kontrollzentrale',
    titleBarStyle: P.MAC ? 'hiddenInset' : 'default',
    trafficLightPosition: { x: 14, y: 14 },
    webPreferences: { preload: path.join(__dirname, 'preload.js'), contextIsolation: true, sandbox: true, webviewTag: true, spellcheck: false },
  });
  if (b.maximized) win.maximize();
  win.once('ready-to-show', () => win.show());
  const remember = () => {
    if (!win || win.isDestroyed()) return;
    settings.bounds = { ...(win.isMaximized() ? settings.bounds || {} : win.getBounds()), maximized: win.isMaximized() };
    saveSettings();
  };
  win.on('resize', debounce(remember, 600));
  win.on('move', debounce(remember, 600));
  // a docked tool window moves along with the app
  const follow = () => { if (dock && dock.docked && dockStage) dock.follow(screenRect(win.getContentBounds(), dockStage)); };
  win.on('move', follow);
  win.on('resize', follow);
  win.on('minimize', () => { if (dock && dock.docked) dock.release(); });
  win.loadFile(path.join(__dirname, 'renderer', 'index.html'));
}

function debounce(fn, ms) {
  let t;
  return (...a) => {
    clearTimeout(t);
    t = setTimeout(() => fn(...a), ms);
  };
}

function menu() {
  if (!P.MAC) {
    Menu.setApplicationMenu(null);
    return;
  }
  Menu.setApplicationMenu(Menu.buildFromTemplate([
    { role: 'appMenu' },
    { role: 'editMenu' },
    { label: 'Ansicht', submenu: [{ role: 'reload' }, { role: 'toggleDevTools' }, { type: 'separator' }, { role: 'togglefullscreen' }] },
    { role: 'windowMenu' },
  ]));
}

// ---------------------------------------------------------------- lifecycle
if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on('second-instance', () => {
    if (win) {
      if (win.isMinimized()) win.restore();
      win.focus();
    }
  });
  // Windows shows notifications (the backup-model switch) only for an app with an id
  if (process.platform === 'win32') app.setAppUserModelId('dev.re-env.kontrollzentrale');
  app.whenReady().then(() => {
    P.fixPath();
    loadSettings();
    menu();
    guardWebviews();
    ipc();
    createWindow();
    dock = new Dock({ platform: PLATFORM, toScreen: (r) => (P.WIN ? screen.dipToScreenRect(win, r) : r) });
    startBridge();
    if (!DEMO) startTails();
    embedMark();
    timers.push(setInterval(embedMark, 20000));
  });
  app.on('window-all-closed', () => app.quit());
  app.on('before-quit', () => {
    timers.forEach(clearInterval);
    if (bridge) bridge.stop();
    if (dock) dock.stop();
    try {
      fs.rmSync(P.paths().embedMark, { force: true });
    } catch { /* gone */ }
    // analyses keep running in ARTEX; only their watcher (re_start.py) stops with the app
    for (const j of jobs.values()) if (j.proc) j.proc.kill();
  });
}
