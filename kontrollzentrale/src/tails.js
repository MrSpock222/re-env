// Follows the suite's log files and the ARTEX agent runs. Plain Node, no Electron, so it is
// tested on its own (tests/tails.test.js). Polling instead of fs.watch: works the same on
// Windows and macOS, survives files that are rotated, truncated or created later.
const fs = require('fs');
const path = require('path');
const { EventEmitter } = require('events');

const BACKLOG_BYTES = 96 * 1024;

class FileTail extends EventEmitter {
  constructor(file, { backlog = BACKLOG_BYTES } = {}) {
    super();
    this.file = file;
    this.backlog = backlog;
    this.pos = -1; // not opened yet
    this.rest = '';
    this.ino = null;
  }

  poll() {
    let st;
    try {
      st = fs.statSync(this.file);
    } catch {
      return;
    }
    let backlog = false;
    if (this.pos === -1 || (this.ino !== null && st.ino !== this.ino && st.ino !== 0)) {
      backlog = this.pos === -1;
      this.pos = Math.max(0, st.size - (this.pos === -1 ? this.backlog : 0));
      this.skipPartial = this.pos > 0;
      this.ino = st.ino;
      this.rest = '';
    }
    if (st.size < this.pos) {
      this.pos = 0; // truncated
      this.rest = '';
    }
    if (st.size === this.pos) return;
    const len = Math.min(st.size - this.pos, 4 * 1024 * 1024);
    const buf = Buffer.alloc(len);
    let fd;
    try {
      fd = fs.openSync(this.file, 'r');
      fs.readSync(fd, buf, 0, len, this.pos);
    } catch {
      return;
    } finally {
      if (fd !== undefined) fs.closeSync(fd);
    }
    this.pos += len;
    let text = this.rest + buf.toString('utf8');
    const lines = text.split(/\r?\n/);
    this.rest = lines.pop();
    if (this.skipPartial) {
      lines.shift(); // the backlog started in the middle of a line
      this.skipPartial = false;
    }
    const out = lines.filter((l) => l.length);
    if (out.length) this.emit('lines', out, { backlog, mtime: st.mtimeMs });
  }
}

// ---------------------------------------------------------------- agent transcripts
function short(v, n = 140) {
  let s = typeof v === 'string' ? v : JSON.stringify(v);
  if (s === undefined) s = '';
  s = s.replace(/\s+/g, ' ').trim();
  return s.length > n ? s.slice(0, n - 1) + '…' : s;
}

// mcp__re-tools__hexdump -> re-tools.hexdump ; mcp__artex-run__report_finding -> artex.report_finding
function toolLabel(name = '') {
  const parts = String(name).split('__');
  if (parts[0] !== 'mcp' || parts.length < 3) return name;
  const server = parts[1].startsWith('artex') ? 'artex' : parts[1];
  return `${server}.${parts.slice(2).join('__')}`;
}

function toolArgs(input) {
  if (!input || typeof input !== 'object') return '';
  const keys = ['path', 'file', 'binary_name', 'name', 'function_name', 'target', 'address', 'offset', 'query',
    'pattern', 'command', 'cmd', 'text', 'title', 'severity', 'url', 'app'];
  const parts = [];
  for (const k of keys) {
    if (input[k] === undefined || input[k] === '') continue;
    let v = input[k];
    if (typeof v === 'string' && /[\\/]/.test(v) && (k === 'path' || k === 'file')) v = v.split(/[\\/]/).pop();
    parts.push(`${k}=${short(v, 60)}`);
    if (parts.length >= 3) break;
  }
  return parts.length ? parts.join(' ') : short(input, 80);
}

// One stream-json event of Claude Code -> display lines [{kind, text}]
function streamEvent(ev) {
  const out = [];
  if (!ev || typeof ev !== 'object') return out;
  if (ev.type === 'system' && ev.subtype === 'init') {
    out.push({ kind: 'sys', text: `Start · Modell ${ev.model || '?'}` });
  } else if (ev.type === 'assistant') {
    for (const c of (ev.message && ev.message.content) || []) {
      if (c.type === 'text' && c.text && c.text.trim()) out.push({ kind: 'text', text: short(c.text, 400) });
      else if (c.type === 'tool_use') out.push({ kind: 'tool', tool: toolLabel(c.name), text: `${toolLabel(c.name)}  ${toolArgs(c.input)}`, id: c.id });
    }
  } else if (ev.type === 'user') {
    const content = ev.message && ev.message.content;
    for (const c of Array.isArray(content) ? content : []) {
      if (c.type !== 'tool_result') continue;
      let t = c.content;
      if (Array.isArray(t)) t = t.map((x) => (x && x.type === 'text' ? x.text : '')).join(' ');
      out.push({ kind: c.is_error ? 'error' : 'result', text: short(t || '(leer)', 160), id: c.tool_use_id });
    }
  } else if (ev.type === 'result') {
    const ok = !ev.is_error && (!ev.subtype || ev.subtype === 'success');
    out.push({ kind: ok ? 'done' : 'error', text: ok ? 'Lauf fertig' : `Lauf abgebrochen: ${short(ev.result || ev.subtype || 'Fehler', 160)}` });
  }
  return out;
}

class RunsWatcher extends EventEmitter {
  constructor(dir, { maxAgeMs = 12 * 3600 * 1000, backlog = 64 * 1024 } = {}) {
    super();
    this.dir = dir;
    this.maxAgeMs = maxAgeMs;
    this.backlog = backlog;
    this.runs = new Map(); // id -> {tail, meta, last, finished, tools, lastAction}
  }

  _meta(id) {
    try {
      return JSON.parse(fs.readFileSync(path.join(this.dir, id, 'run.json'), 'utf8'));
    } catch {
      return {};
    }
  }

  poll() {
    let names = [];
    try {
      names = fs.readdirSync(this.dir);
    } catch {
      return;
    }
    const now = Date.now();
    this._out = [];
    for (const id of names) {
      const stream = path.join(this.dir, id, 'stream.jsonl');
      let st;
      try {
        st = fs.statSync(stream);
      } catch {
        continue;
      }
      if (now - st.mtimeMs > this.maxAgeMs && !this.runs.has(id)) continue;
      let r = this.runs.get(id);
      if (!r) {
        r = { id, tail: new FileTail(stream, { backlog: this.backlog }), meta: {}, last: st.mtimeMs, finished: false, tools: 0, lastAction: '' };
        r.tail.on('lines', (lines, info) => this._lines(r, lines, info));
        this.runs.set(id, r);
      }
      r.meta = this._meta(id);
      r.last = st.mtimeMs;
      r.tail.poll();
    }
    this.emit('runs', this.list());
    if (this._out.length) this.emit('lines', this._out);
    this._out = [];
  }

  _lines(r, lines, info = {}) {
    const out = [];
    for (const raw of lines) {
      let ev;
      try {
        ev = JSON.parse(raw);
      } catch {
        continue;
      }
      for (const l of streamEvent(ev)) {
        if (l.kind === 'tool') {
          r.tools++;
          r.lastAction = l.text;
        } else if (l.kind === 'text') r.lastAction = l.text;
        if (l.kind === 'done' || (l.kind === 'error' && ev.type === 'result')) r.finished = true;
        out.push({ ...l, run: r.id, ...(info.backlog ? { old: true, t: info.mtime } : {}) });
      }
    }
    this._out.push(...out);
  }

  list() {
    const now = Date.now();
    return [...this.runs.values()]
      .map((r) => {
        const m = r.meta || {};
        let state = m.state || (r.finished ? 'done' : now - r.last < 5 * 60 * 1000 ? 'running' : 'idle');
        if (state === 'running' && now - r.last > 30 * 60 * 1000) state = 'idle'; // launcher gone, run.json never closed
        if (state === 'running' && r.finished) state = 'done';
        return {
          id: r.id, role: m.role || 'agent', task: m.task_id != null ? String(m.task_id) : '', slot: m.slot || '',
          model: m.model || '', effort: m.effort || '', started: m.started ? m.started * 1000 : null,
          ended: m.ended ? m.ended * 1000 : null, state, last: r.last, tools: r.tools, lastAction: r.lastAction,
        };
      })
      .sort((a, b) => b.last - a.last);
  }
}

// ---------------------------------------------------------------- focus events
// logs/focus.jsonl: {"t": unix, "tool": "imhex", "file": "x.exe", "select": [a, b], "target": "main"}
function focusEvents(lines) {
  const out = [];
  for (const l of lines) {
    try {
      const e = JSON.parse(l);
      if (e && e.tool) out.push({ ...e, t: (e.t || 0) * 1000 });
    } catch {
      /* partial line */
    }
  }
  return out;
}

// RE-Protokoll line "12:00:01  > hexdump({...})" -> the tool whose window shows it
const RETOOL_WINDOW = {
  detect_it_easy: 'die', file_info: 'die', strings: 'die', floss: 'die', capa: 'die', entropy_map: 'die',
  find_embedded: 'die', yara_scan: 'die', compare_binaries: 'die', radare2: 'die', hexdump: 'imhex',
};
function protokollTool(line) {
  const m = /^\S+\s+>\s+([a-z_0-9]+)\(/.exec(line);
  return m ? RETOOL_WINDOW[m[1]] || null : null;
}

module.exports = { FileTail, RunsWatcher, streamEvent, toolLabel, toolArgs, focusEvents, protokollTool, short };
