// Docking logic (dock.js) with a stand-in for the OS helper.
const test = require('node:test');
const assert = require('node:assert/strict');
const { Dock, windowId, screenRect, MAC_SCRIPT, WIN_SCRIPT } = require('../../src/dock');

function fake() {
  const calls = [];
  const rects = { 11: [100, 100, 800, 600], 22: [50, 60, 700, 500] };
  const call = async (op, id, r) => {
    calls.push([op, id, r && [r.x, r.y, r.width, r.height]]);
    if (!rects[id]) return { ok: false, error: 'Fenster nicht mehr da' };
    const before = rects[id];
    if (r && (op === 'dock' || op === 'move')) rects[id] = [r.x, r.y, r.width, r.height];
    return { ok: true, rect: before };
  };
  return { calls, rects, dock: new Dock({ platform: 'macos', call }) };
}

test('window ids come from the capture source id', () => {
  assert.equal(windowId('window:4242:0'), 4242);
  assert.equal(windowId('screen:1:0'), null);
  assert.equal(windowId(''), null);
});

test('stage rectangle becomes a screen rectangle of the content area', () => {
  assert.deepEqual(screenRect({ x: 200, y: 100, width: 1600, height: 1000 }, { x: 1010.4, y: 52, width: 580.6, height: 330 }),
    { x: 1210, y: 152, width: 581, height: 330 });
  assert.equal(screenRect({ x: 0, y: 0 }, { x: 0, y: 0, width: 10, height: 10 }).width, 200, 'never smaller than usable');
});

test('dock, follow, release: the window goes back to where it was', async () => {
  const { calls, rects, dock } = fake();
  const r = await dock.dock('window:11:0', { x: 10, y: 20, width: 500, height: 300 });
  assert.ok(r.ok);
  assert.deepEqual(dock.state(), { sourceId: 'window:11:0' });
  dock.follow({ x: 30, y: 20, width: 500, height: 300 });
  dock.follow({ x: 40, y: 20, width: 500, height: 300 });   // collapses with the one before
  dock.follow({ x: 50, y: 25, width: 520, height: 300 });
  await dock.busy;
  const moves = calls.filter((c) => c[0] === 'move');
  assert.equal(moves.length, 1, 'quick follows collapse into one move');
  assert.deepEqual(moves[0][2], [50, 25, 520, 300], 'to the newest place');
  await dock.release();
  await dock.busy;
  assert.deepEqual(rects[11], [100, 100, 800, 600], 'back to the original place and size');
  assert.equal(dock.state(), null);
});

test('docking another window puts the first one back', async () => {
  const { rects, dock } = fake();
  await dock.dock('window:11:0', { x: 10, y: 20, width: 500, height: 300 });
  await dock.dock('window:22:0', { x: 10, y: 20, width: 500, height: 300 });
  await dock.busy;
  assert.deepEqual(rects[11], [100, 100, 800, 600]);
  assert.deepEqual(rects[22], [10, 20, 500, 300]);
  assert.deepEqual(dock.state(), { sourceId: 'window:22:0' });
});

test('a closed window is not docked, and a failed follow ends the dock', async () => {
  const { rects, dock } = fake();
  const r = await dock.dock('window:99:0', { x: 0, y: 0, width: 400, height: 300 });
  assert.equal(r.ok, false);
  assert.equal(dock.state(), null);
  await dock.dock('window:11:0', { x: 0, y: 0, width: 400, height: 300 });
  delete rects[11];
  dock.follow({ x: 5, y: 0, width: 400, height: 300 });
  await dock.busy;
  assert.equal(dock.state(), null);
});

test('other platforms say docking is not available', async () => {
  const d = new Dock({ platform: 'linux' });
  assert.equal(d.supported(), false);
  const r = await d.dock('window:1:0', { x: 0, y: 0, width: 400, height: 300 });
  assert.equal(r.ok, false);
  assert.match(r.error, /macOS und Windows/);
});

test('helper scripts are complete', () => {
  assert.match(MAC_SCRIPT, /function run\(argv\)/);
  assert.match(MAC_SCRIPT, /CGWindowListCopyWindowInfo/);
  assert.match(WIN_SCRIPT, /SetWindowPos/);
  assert.match(WIN_SCRIPT, /SetProcessDpiAwarenessContext/);
  assert.ok(/^[\x00-\x7f]*$/.test(WIN_SCRIPT.replace(/Fenster nicht mehr da/, '')), 'PowerShell part stays ASCII');
});
