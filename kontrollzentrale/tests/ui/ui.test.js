// The page in a plain Chromium with the stand-in API (src/renderer/mock.js): layout, form,
// drag & drop, terminals and monitor, at several window sizes. Screenshots go to
// test-results/ (the CI uploads them).
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const path = require('path');
const { chromium } = require('playwright');

const PAGE = 'file://' + path.resolve(__dirname, '../../src/renderer/index.html').replace(/\\/g, '/');
const OUT = path.resolve(__dirname, '../../test-results');
fs.mkdirSync(OUT, { recursive: true });

let browser;
test.before(async () => {
  const exe = process.env.PW_CHROMIUM || (fs.existsSync('/opt/pw-browsers/chromium') ? undefined : undefined);
  browser = await chromium.launch(exe ? { executablePath: exe } : {});
});
test.after(async () => browser && browser.close());

async function open(query = 'scene=busy', size = { width: 1600, height: 960 }) {
  const page = await browser.newPage({ viewport: size });
  const errors = [];
  page.on('pageerror', (e) => errors.push(e.message));
  page.on('console', (m) => m.type() === 'error' && errors.push(m.text()));
  await page.goto(`${PAGE}?${query}`);
  await page.waitForTimeout(1200);
  return { page, errors };
}

test('busy run: status, task, agents, monitor and terminals', async () => {
  const { page, errors } = await open('scene=busy&platform=macos');
  // the task list is polled a moment after the start
  await page.waitForFunction(() => /#6/.test(document.querySelector('#taskLabel').textContent), null, { timeout: 5000 }).catch(() => {});
  assert.match(await page.textContent('#taskLabel'), /#6\s+spool/);
  assert.equal(await page.locator('#suiteList li').count(), 5);
  assert.equal(await page.locator('#agentList .agent .state-dot.running').count(), 3);
  assert.ok(await page.locator('#stage.live').count(), 'the monitor shows the live tally');
  assert.match(await page.textContent('#caption'), /LIVE.*CodeBrowser.*check_beta_token/);
  assert.ok((await page.locator('#term .ln').count()) >= 9, 'agent lines in the terminal');
  await page.click('#termTabs button:has-text("RE-Protokoll")');
  assert.ok(await page.locator('#term .ln.note').count() >= 2, 'notes are highlighted');
  await page.fill('#termFilter', 'hexdump');
  const visible = await page.locator('#term .ln:not(.hidden)').count();
  assert.ok(visible >= 1 && visible < 6, `filter keeps the matching lines (${visible})`);
  // the task (with its approvals) comes with the next task poll, every 4 s
  await page.waitForSelector('#blkApprovals:not([hidden]) .approval', { timeout: 6000 }).catch(() => {});
  assert.equal(await page.locator('#blkApprovals:not([hidden]) .approval').count(), 1);
  await page.screenshot({ path: path.join(OUT, 'busy-macos.png') });
  assert.deepEqual(errors, []);
  await page.close();
});

test('models: every agent shows its model, the backup is marked and announced', async () => {
  const { page, errors } = await open('scene=busy&platform=macos&llm=backup');
  await page.evaluate(() => { window.__notes = []; window.Notification = function (title, o) { window.__notes.push([title, o.body]); }; });
  // first look: all on the selected model
  await page.waitForSelector('#blkModels:not([hidden]) .models li', { timeout: 8000 });
  assert.match(await page.textContent('#blkModels .model-banner'), /Alle auf DeepSeek Flash Uncensored/);
  assert.equal(await page.locator('#blkModels .models li').count(), 5);
  assert.equal(await page.locator('#blkModels .models li.backup').count(), 0);
  assert.match(await page.textContent('#statusbar'), /Modell: DeepSeek Flash Uncensored/);
  // second look: the failover put Qwen to work for Main and Worker
  await page.waitForSelector('#blkModels .model-banner.backup', { timeout: 14000 });
  assert.match(await page.textContent('#blkModels .model-banner'), /BACKUP aktiv Main, Worker: Qwen4 Uncensored/);
  assert.match(await page.textContent('#blkModels .model-banner .why'), /gesperrt.*Grund: AI\/ML API nicht erreichbar/);
  const rows = await page.$$eval('#blkModels .models li', (l) => l.map((x) => [x.querySelector('.who').textContent, x.classList.contains('backup'), x.querySelector('.m').textContent]));
  assert.deepEqual(rows.filter((r) => r[1]).map((r) => r[0]), ['Main', 'Worker']);
  assert.match(rows.find((r) => r[0] === 'Planner')[2], /DeepSeek/);
  assert.match(await page.textContent('#statusbar .cell.backup'), /BACKUP aktiv: Qwen4 Uncensored \(Main, Worker\)/);
  assert.equal(await page.locator('.toast.warn').count(), 2);
  // the list is redrawn 250 ms after the banner (scheduleNow in app.js)
  await page.waitForFunction(() => /Backup springt ein/.test(document.querySelector('#nowList').textContent), null, { timeout: 5000 }).catch(() => {});
  assert.match(await page.textContent('#nowList'), /Backup springt ein: Worker arbeitet mit Qwen4/);
  const notes = await page.evaluate(() => window.__notes);
  assert.equal(notes.length, 2);
  assert.equal(notes[0][0], 'Backup-Modell springt ein');
  await page.screenshot({ path: path.join(OUT, 'models-backup.png') });
  assert.deepEqual(errors, []);
  await page.close();
});

test('tool monitor: picks follow clicks, survive redraws, Automatisch returns to the agent', async () => {
  const { page, errors } = await open('scene=busy&platform=macos');
  const caption = () => page.textContent('#caption');
  assert.match(await caption(), /CodeBrowser/, 'auto: the CodeBrowser, not the project window listed first');
  await page.click('#strip .thumb[data-id="window:2"]');
  assert.match(await caption(), /ImHex/);
  await page.waitForTimeout(3500);   // a window poll and focus events later
  assert.match(await caption(), /ImHex/, 'a manual pick stays');
  await page.click('#strip .thumb[data-id="window:5"]');
  assert.match(await caption(), /Ghidra: Live/, 'the exact window clicked, not the best Ghidra window');
  await page.click('#channels button:has-text("Detect It Easy")');
  assert.match(await caption(), /Detect It Easy/);
  assert.equal(await page.locator('#channels button.on').textContent(), 'Detect It Easy');
  // quick back and forth
  for (const t of ['ImHex', 'Ghidra', 'Detect It Easy', 'ImHex']) await page.click(`#channels button:has-text("${t}")`);
  await page.waitForTimeout(300);
  assert.match(await caption(), /ImHex/);
  await page.click('#channels button:has-text("Automatisch")');
  assert.match(await caption(), /CodeBrowser/, 'Automatisch goes back to where the agent works');
  assert.equal(await page.locator('#strip .thumb.on').getAttribute('data-id'), 'window:1');
  assert.deepEqual(errors, []);
  await page.close();
});

test('a click into the monitor docks the real window, it follows the layout, Lösen puts it back', async () => {
  const { page, errors } = await open('scene=busy&platform=macos');
  assert.match(await page.textContent('#caption'), /Klicken zum Bedienen/);
  assert.ok(await page.locator('#btnUndock[hidden]').count(), 'no Lösen before docking');
  await page.click('#stage');
  await page.waitForFunction(() => window.__dock);
  const d = await page.evaluate(() => window.__dock);
  assert.equal(d.id, 'window:1', 'the window shown is docked');
  const box = await page.locator('#stage').boundingBox();
  assert.ok(Math.abs(d.stage.x - box.x) < 1 && Math.abs(d.stage.width - box.width) < 1, 'over the monitor area');
  assert.match(await page.textContent('#caption'), /angedockt/);
  // drag the splitter between console and right column: the monitor moves, the window follows
  const sp = await page.locator('.split[data-split="right"]').boundingBox();
  await page.mouse.move(sp.x + sp.width / 2, sp.y + 200);
  await page.mouse.down();
  await page.mouse.move(sp.x - 120, sp.y + 200, { steps: 6 });
  await page.mouse.up();
  // the follow runs every 400 ms and may catch the drag halfway: wait for the one at the end
  await page.waitForFunction(() => {
    const d = window.__dock; const r = document.querySelector('#stage').getBoundingClientRect();
    return d && d.follows > 0 && Math.abs(d.stage.x - r.x) < 1;
  }, null, { timeout: 3000 }).catch(() => {});
  const moved = await page.evaluate(() => window.__dock.stage);
  const box2 = await page.locator('#stage').boundingBox();
  assert.ok(Math.abs(moved.x - box2.x) < 1, 'follows to the new place');
  await page.click('#btnUndock');
  assert.equal(await page.evaluate(() => window.__dock), null);
  assert.match(await page.textContent('#caption'), /Klicken zum Bedienen/);
  assert.deepEqual(errors, []);
  await page.close();
});

test('tool container: the tools run inside the monitor, channels switch and pin them', async () => {
  const { page, errors } = await open('scene=busy&platform=macos&gui=on');
  await page.waitForSelector('#stage.show-gui .gui-stand-in');
  assert.match(await page.textContent('#caption'), /CodeBrowser.*in der App/);
  assert.ok(await page.locator('#btnRaise[hidden]').count(), 'no external window to open');
  assert.ok(await page.locator('#btnGui[hidden]').count(), 'already running');
  for (const t of ['Ghidra', 'ImHex', 'Detect It Easy']) assert.ok(await page.locator(`#channels button:has-text("${t}")`).count(), t);
  // a click into the picture belongs to the tool, it does not dock anything
  await page.click('#stage');
  assert.equal(await page.evaluate(() => window.__dock || null), null);
  await page.click('#channels button:has-text("ImHex")');
  await page.waitForFunction(() => window.__gui.raised.includes('gui:3'));
  assert.deepEqual(await page.evaluate(() => window.__gui.pins), ['imhex']);
  await page.waitForTimeout(3500);   // a window poll later the choice still holds
  assert.match(await page.textContent('#caption'), /ImHex/);
  // a tool that is not open yet is opened in the container
  await page.click('#channels button:has-text("Detect It Easy")');
  await page.waitForFunction(() => window.__gui.shown.includes('die'));
  await page.click('#channels button:has-text("Automatisch")');
  await page.waitForFunction(() => window.__gui.pins.at(-1) === '');
  await page.screenshot({ path: path.join(OUT, 'gui-container.png') });
  assert.deepEqual(errors, []);
  await page.close();
});

test('tool container: offered when not set up, starts with one click, output in the terminal', async () => {
  const { page, errors } = await open('scene=busy&platform=macos');
  await page.waitForSelector('#btnGui:not([hidden])');
  assert.match(await page.textContent('#btnGui'), /Tools in die App holen/);
  await page.click('#btnGui');
  await page.waitForSelector('#stage.show-gui', { timeout: 8000 });
  await page.click('#termTabs button:has-text("Analysen")');
  assert.match(await page.textContent('#term'), /load build definition/);
  assert.deepEqual(errors, []);
  await page.close();
});

test('tool container: a built image starts by itself', async () => {
  const { page, errors } = await open('scene=empty&platform=macos&gui=image');
  await page.waitForSelector('#stage.show-gui', { timeout: 8000 });
  assert.deepEqual(errors, []);
  await page.close();
});

test('Groß lays the monitor over the app, Esc makes it small again', async () => {
  const { page, errors } = await open('scene=busy&platform=macos&gui=on');
  const before = await page.locator('#monitor').boundingBox();
  await page.click('#btnBig');
  const big = await page.locator('#monitor').boundingBox();
  assert.ok(big.width > before.width * 1.8 && big.height > before.height, 'covers the app');
  assert.match(await page.textContent('#btnBig'), /Verkleinern/);
  await page.screenshot({ path: path.join(OUT, 'gui-big.png') });
  await page.keyboard.press('Escape');
  const after = await page.locator('#monitor').boundingBox();
  assert.ok(Math.abs(after.width - before.width) < 2, 'back to its place');
  assert.deepEqual(errors, []);
  await page.close();
});

test('windows layout shows the sandbox', async () => {
  const { page, errors } = await open('scene=busy&platform=windows');
  assert.match(await page.textContent('#suiteList'), /Sandbox/);
  assert.match(await page.textContent('#statusbar'), /Sandbox offline/);
  await page.screenshot({ path: path.join(OUT, 'busy-windows.png') });
  assert.deepEqual(errors, []);
  await page.close();
});

test('suite down: the console says what to do', async () => {
  const { page, errors } = await open('scene=down');
  assert.ok(await page.isVisible('#consoleDown'));
  assert.match(await page.textContent('#downTitle'), /ARTEX läuft nicht/);
  assert.match(await page.textContent('#stageEmpty'), /Kein Tool-Fenster offen/);
  assert.doesNotMatch(await page.textContent('#stageEmpty'), /null|undefined/);
  await page.screenshot({ path: path.join(OUT, 'down.png') });
  assert.deepEqual(errors, []);
  await page.close();
});

test('new analysis: file, folder, links, authorization and blocked hosts', async () => {
  const { page, errors } = await open('scene=busy');
  await page.click('#btnNew');
  assert.ok(await page.isVisible('#newDlg'));
  assert.ok(await page.isDisabled('#btnStart'), 'nothing to start yet');
  await page.click('#btnPickFiles');
  await page.waitForSelector('.target .tmeta:has-text("sha256")');
  assert.ok(await page.isEnabled('#btnStart'));
  assert.match(await page.textContent('#summary'), /statisch.*Opus 5\.6/);
  await page.waitForSelector('#fsHistory:not([hidden])');
  assert.match(await page.textContent('#historyList'), /#5/);
  await page.click('#segMode button:has-text("Auto")');
  await page.check('#own');
  assert.ok(await page.isVisible('#ownNet'), 'server options for own program in auto mode');
  await page.fill('#linkInput', 'example.com');
  await page.click('#btnAddLink');
  assert.ok(await page.isVisible('#fsWeb'));
  assert.ok(await page.isDisabled('#btnStart'), 'a website needs the confirmation');
  await page.check('#authorized');
  assert.ok(await page.isEnabled('#btnStart'));
  assert.match(await page.textContent('#btnStart'), /2 Analysen starten/);
  await page.fill('#linkInput', 'https://www.instagram.com/someone');
  await page.click('#btnAddLink');
  assert.ok(await page.isDisabled('#btnStart'), 'a blocked host stops the start');
  assert.match(await page.textContent('.target.bad'), /gesperrt/);
  await page.click('.target.bad .icon-btn');
  await page.fill('#linkInput', 'https://downloads.example.com/tool-1.2.exe');
  await page.click('#btnAddLink');
  assert.ok(await page.locator('.target button:has-text("Herunterladen")').count(), 'a link to a file can be downloaded');
  await page.screenshot({ path: path.join(OUT, 'new-analysis.png') });
  await page.click('.target:has-text("tool-1.2.exe") .icon-btn[aria-label*="entfernen"]');
  await page.click('#btnStart');
  await page.waitForSelector('#newDlg:not([open])', { state: 'attached' });
  assert.match(await page.textContent('.toasts'), /Analysen gestartet/);
  assert.deepEqual(errors, []);
  await page.close();
});

test('drag and drop of files and a folder opens the form with them', async () => {
  const { page, errors } = await open('scene=busy');
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(['MZ'], 'spool.exe'));
    dt.items.add(new File(['MZ'], 'WebView2Loader.dll'));
    window.dispatchEvent(new DragEvent('dragenter', { dataTransfer: dt, bubbles: true }));
  });
  assert.ok(await page.isVisible('#drop'), 'drop overlay');
  await page.evaluate(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(['MZ'], 'spool.exe'));
    dt.items.add(new File(['MZ'], 'WebView2Loader.dll'));
    window.dispatchEvent(new DragEvent('drop', { dataTransfer: dt, bubbles: true, cancelable: true }));
  });
  await page.waitForSelector('#newDlg[open]');
  await page.waitForFunction(() => document.querySelectorAll('#targetList .target').length === 2
    && [...document.querySelectorAll('#targetList .target .kind')].every((k) => k.textContent === 'Datei'));
  assert.ok(await page.isVisible('#grouping'), 'two files: together or each');
  assert.match(await page.textContent('#summary'), /mit 1 weiteren Datei/);
  await page.check('input[name=grouping][value=each]');
  assert.match(await page.textContent('#btnStart'), /2 Analysen starten/);
  assert.deepEqual(errors, []);
  await page.close();
});

test('splitters resize the panes and the layout holds from 1080 to 2560 px', async () => {
  const { page, errors } = await open('scene=busy');
  const before = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--left'));
  const box = await page.locator('.split[data-split=left]').boundingBox();
  await page.mouse.move(box.x + 2, box.y + 200);
  await page.mouse.down();
  await page.mouse.move(box.x + 80, box.y + 200, { steps: 4 });
  await page.mouse.up();
  const after = await page.evaluate(() => getComputedStyle(document.documentElement).getPropertyValue('--left'));
  assert.notEqual(before.trim(), after.trim());
  for (const [w, hgt] of [[1080, 680], [1366, 768], [1920, 1080], [2560, 1440]]) {
    await page.setViewportSize({ width: w, height: hgt });
    await page.waitForTimeout(150);
    const over = await page.evaluate(() => Math.max(document.documentElement.scrollWidth,
      document.querySelector('#right').getBoundingClientRect().right, document.querySelector('.topbar').scrollWidth) - window.innerWidth);
    assert.ok(over <= 1, `everything fits at ${w} px (${over} px too wide)`);
    const term = await page.locator('#term').boundingBox();
    const stage = await page.locator('#stage').boundingBox();
    assert.ok(term.height > 80 && stage.height > 120, `monitor and terminal keep room at ${w}x${hgt}`);
    await page.screenshot({ path: path.join(OUT, `size-${w}.png`) });
  }
  assert.deepEqual(errors, []);
  await page.close();
});
