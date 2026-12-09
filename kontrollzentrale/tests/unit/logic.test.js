// Plain Node tests of the parts that do not need Electron: log tails, agent transcripts,
// tool windows, and how the form becomes re_start.py command lines.
const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { FileTail, RunsWatcher, streamEvent, toolLabel, focusEvents, protokollTool } = require('../../src/tails');
const { classify, windowFor } = require('../../src/windows');
const { buildJobs, taskFromLine } = require('../../src/jobs');

const tmp = () => fs.mkdtempSync(path.join(os.tmpdir(), 'kz-'));

test('FileTail: backlog, new lines, partial lines, truncation', () => {
  const f = path.join(tmp(), 'a.log');
  fs.writeFileSync(f, 'one\ntwo\n');
  const t = new FileTail(f);
  const got = [];
  t.on('lines', (l) => got.push(...l));
  t.poll();
  assert.deepEqual(got, ['one', 'two']);
  fs.appendFileSync(f, 'thr');
  t.poll();
  assert.deepEqual(got, ['one', 'two']);
  fs.appendFileSync(f, 'ee\nfour\n');
  t.poll();
  assert.deepEqual(got, ['one', 'two', 'three', 'four']);
  fs.writeFileSync(f, 'new\n');
  t.poll();
  assert.equal(got.at(-1), 'new');
});

test('FileTail: a file that appears later and a big backlog starts on a whole line', () => {
  const f = path.join(tmp(), 'late.log');
  const t = new FileTail(f, { backlog: 10 });
  const got = [];
  t.on('lines', (l) => got.push(...l));
  t.poll();
  assert.deepEqual(got, []);
  fs.writeFileSync(f, 'aaaaaaaaaa\nbbbb\ncc\n');
  t.poll();
  assert.deepEqual(got, ['bbbb', 'cc']);
  assert.ok(!got.includes('aaaaaaaaaa'));
});

test('toolLabel shortens MCP names', () => {
  assert.equal(toolLabel('mcp__re-tools__hexdump'), 're-tools.hexdump');
  assert.equal(toolLabel('mcp__artex-run__report_finding'), 'artex.report_finding');
  assert.equal(toolLabel('mcp__ghidra-live__decompile_function'), 'ghidra-live.decompile_function');
  assert.equal(toolLabel('Bash'), 'Bash');
});

test('streamEvent turns Claude Code stream-json into lines', () => {
  const a = streamEvent({ type: 'assistant', message: { content: [{ type: 'text', text: 'Looking at main' }, { type: 'tool_use', id: 'x', name: 'mcp__re-tools__hexdump', input: { path: 'C:\\t\\spool.exe', offset: 16 } }] } });
  assert.equal(a[0].kind, 'text');
  assert.equal(a[1].kind, 'tool');
  assert.match(a[1].text, /re-tools\.hexdump\s+path=spool\.exe offset=16/);
  const r = streamEvent({ type: 'user', message: { content: [{ type: 'tool_result', tool_use_id: 'x', content: [{ type: 'text', text: '00 01' }] }] } });
  assert.deepEqual(r[0], { kind: 'result', text: '00 01', id: 'x' });
  assert.equal(streamEvent({ type: 'result', subtype: 'success' })[0].kind, 'done');
  assert.equal(streamEvent({ type: 'result', is_error: true, result: 'boom' })[0].kind, 'error');
});

test('RunsWatcher lists runs with run.json and follows their transcripts', () => {
  const dir = tmp();
  const run = path.join(dir, 'r1');
  fs.mkdirSync(run);
  fs.writeFileSync(path.join(run, 'run.json'), JSON.stringify({ role: 'planner', task_id: 6, state: 'running', started: Date.now() / 1000 }));
  fs.writeFileSync(path.join(run, 'stream.jsonl'), JSON.stringify({ type: 'assistant', message: { content: [{ type: 'tool_use', name: 'mcp__ghidra-live__goto', input: { target: 'main' } }] } }) + '\n');
  const w = new RunsWatcher(dir);
  const lines = [];
  let list = [];
  w.on('lines', (l) => lines.push(...l));
  w.on('runs', (l) => { list = l; });
  w.poll();
  assert.equal(lines[0].run, 'r1');
  assert.equal(list[0].role, 'planner');
  assert.equal(list[0].task, '6');
  assert.equal(list[0].state, 'running');
  assert.equal(list[0].tools, 1);
  fs.appendFileSync(path.join(run, 'stream.jsonl'), JSON.stringify({ type: 'result', subtype: 'success' }) + '\n');
  w.poll();
  assert.equal(list[0].state, 'done');
});

test('focus events and RE-Protokoll lines name the tool window', () => {
  const e = focusEvents(['{"t": 10, "tool": "imhex", "select": [1, 2]}', 'garbage']);
  assert.equal(e.length, 1);
  assert.equal(e[0].t, 10000);
  assert.equal(protokollTool('12:00:01  > hexdump({"path": "x"})'), 'imhex');
  assert.equal(protokollTool('12:00:01  > capa({"path": "x"})'), 'die');
  assert.equal(protokollTool('12:00:01    = ok'), null);
});

test('window titles map to tools; Windows shows sandbox tools in the sandbox window', () => {
  assert.equal(classify('CodeBrowser: Live:/spool.exe'), 'ghidra');
  assert.equal(classify('Ghidra Live (Claude)'), null);
  assert.equal(classify('Windows Sandbox'), 'sandbox');
  assert.equal(classify('ImHex - spool.exe'), 'imhex');
  assert.equal(classify('Detect It Easy v3.10'), 'die');
  assert.equal(classify('Untitled - Notepad'), null);
  assert.equal(windowFor('imhex', 'windows'), 'sandbox');
  assert.equal(windowFor('imhex', 'macos'), 'imhex');
  assert.equal(windowFor('ghidra', 'windows'), 'ghidra');
});

test('buildJobs: one file, defaults', () => {
  const [j] = buildJobs({ targets: [{ kind: 'file', path: '/x/a.exe', name: 'a.exe' }], mode: 'static', model: 'opus' });
  assert.deepEqual(j.args, ['/x/a.exe', '--mode', 'static', '--model', 'opus', '--no-browser']);
});

test('buildJobs: several files together use --with, each makes one job per file', () => {
  const targets = [{ kind: 'file', path: '/x/a.exe', name: 'a.exe' }, { kind: 'file', path: '/x/b.dll', name: 'b.dll' }];
  const [t] = buildJobs({ targets, grouping: 'together', main: '/x/b.dll', mode: 'auto', goal: 'Lizenzprüfung finden', effort: 'high' });
  assert.deepEqual(t.args, ['/x/b.dll', '--mode', 'auto', '--with', '/x/a.exe', '--goal', 'Lizenzprüfung finden', '--effort', 'high', '--no-browser']);
  const each = buildJobs({ targets, grouping: 'each', mode: 'static', history: false });
  assert.equal(each.length, 2);
  assert.ok(each[1].args.includes('--no-history'));
});

test('buildJobs: own program with network options only outside static mode', () => {
  const base = { targets: [{ kind: 'file', path: '/x/a.exe' }], own: true, scope: ['update.example.com'] };
  assert.deepEqual(buildJobs({ ...base, mode: 'static' })[0].args, ['/x/a.exe', '--mode', 'static', '--own', '--no-browser']);
  const dyn = buildJobs({ ...base, mode: 'dynamic', autoApprove: false })[0].args;
  assert.ok(dyn.includes('--own') && dyn.includes('--no-auto-approve'));
  assert.deepEqual(dyn.slice(dyn.indexOf('--scope'), dyn.indexOf('--scope') + 2), ['--scope', 'update.example.com']);
});

test('buildJobs: websites need the authorization and get --authorized', () => {
  const targets = [{ kind: 'url', path: 'https://example.com/', name: 'example.com' }];
  assert.throws(() => buildJobs({ targets, web: 'active' }), /gehört dir/);
  const [j] = buildJobs({ targets, web: 'active', authorized: true, webScope: ['api.example.com'], skipPreflight: true });
  assert.deepEqual(j.args, ['https://example.com/', '--web', 'active', '--authorized', '--scope', 'api.example.com', '--no-browser', '--no-preflight']);
  assert.throws(() => buildJobs({ targets: [] }), /Kein Ziel/);
});

test('taskFromLine reads the task id re_start prints', () => {
  assert.equal(taskFromLine('@kz task=17'), '17');
  assert.equal(taskFromLine('01:02:03 task 9 started for a.exe (static'), '9');
  assert.equal(taskFromLine('watching task 9'), null);
});
