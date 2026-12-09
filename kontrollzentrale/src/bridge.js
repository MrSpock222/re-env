// Runs control_bridge.py once and talks to it over JSON lines (see that file).
const { spawn } = require('child_process');
const readline = require('readline');
const { EventEmitter } = require('events');

class Bridge extends EventEmitter {
  constructor({ python, script, env }) {
    super();
    this.python = python;
    this.script = script;
    this.env = env || {};
    this.seq = 0;
    this.pending = new Map();
    this.proc = null;
    this.stopped = false;
    this.restarts = 0;
    this.lastError = '';
  }

  start() {
    this.stopped = false;
    const env = { ...process.env, PYTHONIOENCODING: 'utf-8', PYTHONUNBUFFERED: '1', RE_ENV_KZ: '1', ...this.env };
    let proc;
    try {
      proc = spawn(this.python, ['-u', this.script], { env, windowsHide: true, stdio: ['pipe', 'pipe', 'pipe'] });
    } catch (e) {
      this.lastError = String(e.message || e);
      this.emit('state', { up: false, error: this.lastError });
      return;
    }
    this.proc = proc;
    proc.on('error', (e) => {
      this.lastError = `Python nicht startbar (${this.python}): ${e.message}`;
      this.emit('state', { up: false, error: this.lastError });
    });
    readline.createInterface({ input: proc.stdout }).on('line', (line) => this._line(line));
    readline.createInterface({ input: proc.stderr }).on('line', (line) => {
      this.lastError = line;
      this.emit('stderr', line);
    });
    proc.on('exit', (code) => {
      this.proc = null;
      for (const [, p] of this.pending) p.reject(new Error('Brücke beendet'));
      this.pending.clear();
      this.emit('state', { up: false, error: this.lastError || `exit ${code}` });
      if (!this.stopped) {
        const wait = Math.min(30000, 1000 * 2 ** Math.min(this.restarts++, 5));
        setTimeout(() => !this.stopped && this.start(), wait);
      }
    });
  }

  _line(line) {
    let msg;
    try {
      msg = JSON.parse(line);
    } catch {
      return;
    }
    if (msg.event) {
      if (msg.event === 'ready') {
        this.restarts = 0;
        this.emit('state', { up: true });
      }
      this.emit('event', msg);
      return;
    }
    const p = this.pending.get(msg.id);
    if (!p) return;
    this.pending.delete(msg.id);
    clearTimeout(p.timer);
    if (msg.ok) p.resolve(msg.result);
    else p.reject(new Error(msg.error || 'Fehler'));
  }

  call(cmd, args = {}, timeoutMs = 60000) {
    if (!this.proc) return Promise.reject(new Error(this.lastError || 'Brücke läuft nicht'));
    const id = ++this.seq;
    return new Promise((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.delete(id);
        reject(new Error(`${cmd}: keine Antwort nach ${Math.round(timeoutMs / 1000)} s`));
      }, timeoutMs);
      this.pending.set(id, { resolve, reject, timer });
      this.proc.stdin.write(JSON.stringify({ id, cmd, args }) + '\n');
    });
  }

  stop() {
    this.stopped = true;
    if (this.proc) this.proc.kill();
  }
}

module.exports = { Bridge };
