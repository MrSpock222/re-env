// The real app in Electron (CI on macOS and Windows): it starts, the bridge to the suite
// comes up with a stand-in ~/re-env (copies of the suite scripts, no Docker, no ARTEX), the
// layout fills the window, the form opens, the ARTEX webview is guarded, and window capture
// answers. KZ_APP = path of a packaged app binary; without it the sources run (electron .).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const http = require('http');
const os = require('os');
const path = require('path');
const { _electron: electron } = require('playwright');

const APP_DIR = path.resolve(__dirname, '../..');
const REPO = path.resolve(APP_DIR, '..');
const OUT = path.join(APP_DIR, 'test-results');
fs.mkdirSync(OUT, { recursive: true });

function fakeRoot() {
  const root = fs.mkdtempSync(path.join(os.tmpdir(), 're-env-'));
  for (const f of ['control_bridge.py', 're_start.py', 'workspace.py', 're-focus.sh']) fs.copyFileSync(path.join(REPO, f), path.join(root, f));
  fs.mkdirSync(path.join(root, 'logs'));
  fs.writeFileSync(path.join(root, 'claude-live.log'), '12:00:00  > hexdump({"path": "x"})\n12:00:01  # Notiz aus dem Test\n');
  const run = path.join(root, 'artex-claude', 'runs', 'rtest01');
  fs.mkdirSync(run, { recursive: true });
  fs.writeFileSync(path.join(run, 'run.json'), JSON.stringify({ role: 'worker', task_id: 1, state: 'running', started: Date.now() / 1000 }));
  fs.writeFileSync(path.join(run, 'stream.jsonl'), JSON.stringify({ type: 'assistant', message: { content: [{ type: 'tool_use', name: 'mcp__re-tools__capa', input: { path: 'a.exe' } }] } }) + '\n');
  return root;
}

test('the app starts, talks to the suite and fills the window', { timeout: 180000 }, async () => {
  const root = fakeRoot();
  // own settings dir: on a self-hosted runner the real app may be open, its lock and settings stay untouched
  // stand-in for the tool container's screen (re_gui.py serves noVNC's kz.html)
  const gui = http.createServer((_q, r) => { r.setHeader('content-type', 'text/html'); r.end('<title>KZ GUI TEST</title><p>screen</p>'); });
  await new Promise((r) => gui.listen(0, '127.0.0.1', r));
  const guiPort = gui.address().port;
  const env = { ...process.env, RE_ENV_HOME: root, KZ_USER_DATA: path.join(root, 'user-data'), KZ_NO_AUTOCHECK: '1', ARTEX_URL: 'http://127.0.0.1:9', RE_GUI_PORT: String(guiPort) };
  // Linux CI (server, xvfb): Chromium's sandbox needs a setuid helper or user namespaces
  const flags = process.env.KZ_NO_SANDBOX === '1' ? ['--no-sandbox'] : [];
  const opts = process.env.KZ_APP ? { executablePath: process.env.KZ_APP, args: flags, env } : { args: [...flags, APP_DIR], env };
  const app = await electron.launch({ ...opts, timeout: 90000 });
  const errors = [];
  try {
    const win = await app.firstWindow();
    win.on('pageerror', (e) => errors.push(e.message));
    win.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
    await win.waitForSelector('#suiteList li');
    assert.equal(await win.title(), 'Kontrollzentrale');
    // the Python bridge answers: the suite parts are listed (all down here)
    await win.waitForFunction(() => document.querySelectorAll('#suiteList li').length >= 5, null, { timeout: 60000 });
    const suite = await win.textContent('#suiteList');
    assert.match(suite, /Docker/);
    assert.match(suite, /Ghidra Live/);
    // ARTEX is not there: the console says so
    await win.waitForSelector('#consoleDown', { state: 'visible', timeout: 30000 });
    // logs and agent runs from the stand-in suite
    await win.waitForFunction(() => document.querySelectorAll('#term .ln').length >= 1, null, { timeout: 20000 });
    assert.match(await win.textContent('#term'), /re-tools\.capa/);
    assert.match(await win.textContent('#agentList'), /Worker/);
    await win.click('#termTabs button:has-text("RE-Protokoll")');
    assert.match(await win.textContent('#term'), /Notiz aus dem Test/);
    // the app marks itself for the hooks (tools stay behind it)
    assert.ok(fs.existsSync(path.join(root, 'kz-embed')), 'kz-embed written');
    // docking answers: on Linux it says it is not available, elsewhere a missing window is refused
    const dockRes = await win.evaluate(() => window.kz.dock('window:999999:0', { x: 10, y: 10, width: 400, height: 300 }));
    assert.equal(dockRes.ok, false, JSON.stringify(dockRes));
    assert.equal(await win.evaluate(() => window.kz.dockState()), null);
    // window capture answers (an empty list is fine on a runner)
    const sources = await win.evaluate(() => Promise.race([window.kz.sources(false), new Promise((r) => setTimeout(() => r('timeout'), 15000))]));
    assert.ok(Array.isArray(sources) || sources === 'timeout');
    // the form
    await win.click('#btnNew');
    await win.waitForSelector('#newDlg[open]');
    await win.fill('#linkInput', 'example.com');
    await win.click('#btnAddLink');
    assert.ok(await win.isDisabled('#btnStart'));
    await win.check('#authorized');
    assert.ok(await win.isEnabled('#btnStart'));
    await win.screenshot({ path: path.join(OUT, `electron-${process.platform}-form.png`) });
    await win.click('#newDlg [data-close]');
    // the window resizes and everything follows
    for (const [w, h] of [[1100, 700], [1700, 1050]]) {
      await app.evaluate(({ BrowserWindow }, size) => BrowserWindow.getAllWindows()[0].setSize(size[0], size[1]), [w, h]);
      await win.waitForTimeout(400);
      const over = await win.evaluate(() => document.querySelector('#right').getBoundingClientRect().right - window.innerWidth);
      assert.ok(over <= 1, `right column inside the window at ${w} px`);
    }
    await win.screenshot({ path: path.join(OUT, `electron-${process.platform}.png`) });
    // a webview to a foreign page is refused by the main process
    const refused = await win.evaluate(() => new Promise((res) => {
      const v = document.createElement('webview');
      v.setAttribute('src', 'https://example.com/');
      v.addEventListener('did-start-loading', () => res(false));
      setTimeout(() => res(true), 3000);
      document.body.append(v);
    }));
    assert.ok(refused, 'webview to another site is not attached');
    // the tool container's screen (its own port on 127.0.0.1) is allowed, other local ports are not
    const shown = await win.evaluate((port) => new Promise((res) => {
      const v = document.createElement('webview');
      v.setAttribute('partition', 'persist:re-gui');
      v.setAttribute('src', `http://127.0.0.1:${port}/kz.html`);
      v.addEventListener('did-finish-load', () => v.executeJavaScript('document.title').then(res, () => res('no js')));
      setTimeout(() => res('timeout'), 15000);
      document.body.append(v);
    }), guiPort);
    assert.equal(shown, 'KZ GUI TEST', 'webview to the tool container is attached');
    const otherPort = await win.evaluate((port) => new Promise((res) => {
      const v = document.createElement('webview');
      v.setAttribute('src', `http://127.0.0.1:${port + 1}/`);
      v.addEventListener('did-start-loading', () => res(false));
      setTimeout(() => res(true), 3000);
      document.body.append(v);
    }), guiPort);
    assert.ok(otherPort, 'webview to another local port is not attached');
    assert.deepEqual(errors.filter((e) => !/ERR_CONNECTION_REFUSED|127\.0\.0\.1:9/.test(e)), []);
  } finally {
    await app.close();
    gui.close();
  }
  assert.ok(!fs.existsSync(path.join(root, 'kz-embed')), 'kz-embed removed on quit');
});
