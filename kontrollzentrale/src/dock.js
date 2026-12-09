// Docking: the real tool window (Ghidra, ImHex, DIE, the Windows Sandbox) is laid exactly over
// the monitor area and brought to the front, so it is used directly, as if it were part of the
// app. It follows when the app moves or resizes. Clicking anywhere else in the app brings the
// app back in front; the tool then sits behind it and the monitor shows it live again.
//
// macOS: System Events (UI scripting) through osascript, one call per action. Needs the
//   Accessibility permission for the Kontrollzentrale (asked once) and lets macOS ask once
//   whether the app may control "System Events".
// Windows: one long-running PowerShell with a few user32 calls (no permission needed).
// The window id comes from the capture source id ("window:<id>:<n>"): the CGWindowID on
// macOS, the HWND on Windows.
const { spawn, execFile } = require('child_process');
const readline = require('readline');

function windowId(sourceId) {
  const m = /^window:(\d+):/.exec(String(sourceId || ''));
  return m ? Number(m[1]) : null;
}

// Stage rectangle (CSS px inside the page) -> screen rectangle (DIP) of the content area.
function screenRect(content, r) {
  return {
    x: Math.round(content.x + r.x), y: Math.round(content.y + r.y),
    width: Math.max(200, Math.round(r.width)), height: Math.max(150, Math.round(r.height)),
  };
}

// ---------------------------------------------------------------- macOS
// JXA: find the window by its CGWindowID (owner pid + bounds), then the matching System Events
// window of that process (same position and size), move/resize it, raise it, activate the app.
const MAC_SCRIPT = String.raw`
ObjC.import('CoreGraphics');
function run(argv) {
  const [op, wid, x, y, w, h] = argv;
  // 8 = kCGWindowListOptionIncludingWindow
  const info = ObjC.deepUnwrap(ObjC.castRefToObject($.CGWindowListCopyWindowInfo(8, Number(wid)))) || [];
  if (!info.length) return JSON.stringify({ ok: false, error: 'Fenster nicht mehr da' });
  const pid = info[0].kCGWindowOwnerPID;
  const b = info[0].kCGWindowBounds;
  const cur = [b.X, b.Y, b.Width, b.Height].map(Math.round);
  if (op === 'rect') return JSON.stringify({ ok: true, rect: cur, pid });
  const se = Application('System Events');
  const procs = se.processes.whose({ unixId: pid })();
  if (!procs.length) return JSON.stringify({ ok: false, error: 'Programm nicht gefunden' });
  const p = procs[0];
  const wins = p.windows();
  let target = null;
  for (const cand of wins) {
    try {
      const pos = cand.position(), size = cand.size();
      if (Math.abs(pos[0] - cur[0]) <= 2 && Math.abs(pos[1] - cur[1]) <= 2 && Math.abs(size[0] - cur[2]) <= 2 && Math.abs(size[1] - cur[3]) <= 2) { target = cand; break; }
    } catch (e) { /* window without geometry */ }
  }
  if (!target && wins.length === 1) target = wins[0];
  if (!target) return JSON.stringify({ ok: false, error: 'Fenster in den Bedienungshilfen nicht gefunden' });
  if (op === 'dock' || op === 'move') {
    target.position = [Number(x), Number(y)];
    target.size = [Number(w), Number(h)];
  }
  if (op === 'dock' || op === 'raise') {
    p.frontmost = true;
    try { target.actions.byName('AXRaise').perform(); } catch (e) { /* not offered */ }
  }
  return JSON.stringify({ ok: true, rect: cur, pid });
}`;

function macCall(args) {
  return new Promise((resolve) => {
    execFile('osascript', ['-l', 'JavaScript', '-e', MAC_SCRIPT, ...args.map(String)], { timeout: 8000 }, (err, stdout, stderr) => {
      if (err) {
        const msg = String(stderr || err.message);
        if (/-1719|-25211|assistive|Bedienungshilfen|not allowed assistive/i.test(msg)) return resolve({ ok: false, error: 'access', detail: msg.trim() });
        if (/-1743|Not authorized to send Apple events/i.test(msg)) return resolve({ ok: false, error: 'automation', detail: msg.trim() });
        return resolve({ ok: false, error: msg.trim().split('\n').pop() });
      }
      try { resolve(JSON.parse(String(stdout).trim())); } catch { resolve({ ok: false, error: String(stdout).trim() }); }
    });
  });
}

// ---------------------------------------------------------------- Windows
// Commands on stdin: "<id> <op> <hwnd> [x y w h]" (physical pixels); answers JSON on stdout.
const WIN_SCRIPT = String.raw`
$ErrorActionPreference = 'Stop'
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class KzWin {
  [StructLayout(LayoutKind.Sequential)] public struct RECT { public int L, T, R, B; }
  [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int w, int hh, uint f);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr h, IntPtr pid);
  [DllImport("kernel32.dll")] public static extern uint GetCurrentThreadId();
  [DllImport("user32.dll")] public static extern bool AttachThreadInput(uint a, uint b, bool on);
  [DllImport("user32.dll")] public static extern bool SetProcessDpiAwarenessContext(IntPtr v);
  public static void Front(IntPtr h) {
    IntPtr fg = GetForegroundWindow();
    uint fgT = GetWindowThreadProcessId(fg, IntPtr.Zero), me = GetCurrentThreadId();
    if (fgT != me) AttachThreadInput(me, fgT, true);
    SetWindowPos(h, IntPtr.Zero, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040);  // top of the z-order
    SetForegroundWindow(h);
    if (fgT != me) AttachThreadInput(me, fgT, false);
  }
}
"@
[void][KzWin]::SetProcessDpiAwarenessContext([IntPtr](-4))   # per monitor v2: physical pixels
while ($null -ne ($line = [Console]::In.ReadLine())) {
  $a = $line.Split(' ')
  $out = @{ id = $a[0]; ok = $true }
  try {
    $h = [IntPtr][long]$a[2]
    if (-not [KzWin]::IsWindow($h)) { throw 'Fenster nicht mehr da' }
    $r = New-Object KzWin+RECT; [void][KzWin]::GetWindowRect($h, [ref]$r)
    $out.rect = @($r.L, $r.T, ($r.R - $r.L), ($r.B - $r.T))
    if ($a[1] -eq 'dock' -or $a[1] -eq 'move') {
      if ([KzWin]::IsIconic($h)) { [void][KzWin]::ShowWindow($h, 9) }
      [void][KzWin]::SetWindowPos($h, [IntPtr]::Zero, [int]$a[3], [int]$a[4], [int]$a[5], [int]$a[6], 0x0004 | 0x0010 | 0x0040)
    }
    if ($a[1] -eq 'dock' -or $a[1] -eq 'raise') { [KzWin]::Front($h) }
  } catch { $out.ok = $false; $out.error = "$_" }
  [Console]::Out.WriteLine(($out | ConvertTo-Json -Compress))
  [Console]::Out.Flush()
}`;

class WinHelper {
  constructor() {
    this.proc = null;
    this.seq = 0;
    this.pending = new Map();
  }
  start() {
    if (this.proc) return;
    const enc = Buffer.from(WIN_SCRIPT, 'utf16le').toString('base64');
    this.proc = spawn('powershell.exe', ['-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-EncodedCommand', enc], { windowsHide: true });
    readline.createInterface({ input: this.proc.stdout }).on('line', (l) => {
      let m;
      try { m = JSON.parse(l); } catch { return; }
      const p = this.pending.get(String(m.id));
      if (p) { this.pending.delete(String(m.id)); p(m); }
    });
    this.proc.on('exit', () => {
      this.proc = null;
      for (const p of this.pending.values()) p({ ok: false, error: 'Fenster-Helfer beendet' });
      this.pending.clear();
    });
  }
  call(op, hwnd, r) {
    this.start();
    const id = String(++this.seq);
    return new Promise((resolve) => {
      this.pending.set(id, resolve);
      setTimeout(() => { if (this.pending.delete(id)) resolve({ ok: false, error: 'keine Antwort vom Fenster-Helfer' }); }, 8000);
      this.proc.stdin.write([id, op, hwnd, ...(r ? [r.x, r.y, r.width, r.height] : [])].join(' ') + '\n');
    });
  }
  stop() {
    if (this.proc) this.proc.kill();
  }
}

// ---------------------------------------------------------------- the dock
class Dock {
  // platform: 'macos' | 'windows' | other; toScreen(rect DIP) -> rect in the helper's units
  constructor({ platform, toScreen = (r) => r, call = null }) {
    this.platform = platform;
    this.toScreen = toScreen;
    this.win = platform === 'windows' ? new WinHelper() : null;
    this.call = call || ((op, id, r) => (platform === 'macos'
      ? macCall(r ? [op, id, r.x, r.y, r.width, r.height] : [op, id])
      : platform === 'windows' ? this.win.call(op, id, r) : Promise.resolve({ ok: false, error: 'Andocken gibt es nur auf macOS und Windows' })));
    this.docked = null;        // { id, rect }
    this.original = new Map(); // window id -> rect before the first dock
    this.busy = Promise.resolve();
    this.nextMove = null;
  }

  supported() {
    return this.platform === 'macos' || this.platform === 'windows';
  }

  // one action at a time; moves in between collapse to the newest
  _queue(fn) {
    const run = this.busy.then(fn, fn);
    this.busy = run.catch(() => {});
    return run;
  }

  async dock(sourceId, rect) {
    const id = windowId(sourceId);
    if (id === null) return { ok: false, error: 'kein Fenster' };
    const r = this.toScreen(rect);
    // one docked window at a time: the one docked before goes back to where it was
    if (this.docked && this.docked.id !== id) await this.release();
    return this._queue(async () => {
      const res = await this.call('dock', id, r);
      if (res.ok) {
        if (!this.original.has(id) && res.rect) this.original.set(id, { x: res.rect[0], y: res.rect[1], width: res.rect[2], height: res.rect[3] });
        this.docked = { id, sourceId, rect };
      }
      return res;
    });
  }

  // the app moved or the monitor changed size: the docked window follows (no raise)
  follow(rect) {
    if (!this.docked) return;
    this.docked.rect = rect;
    if (this.nextMove) return;
    this.nextMove = true;
    this._queue(async () => {
      this.nextMove = null;
      if (!this.docked) return;
      const res = await this.call('move', this.docked.id, this.toScreen(this.docked.rect));
      if (!res.ok) this.docked = null;
    });
  }

  raise() {
    if (!this.docked) return Promise.resolve({ ok: false });
    const id = this.docked.id;
    return this._queue(() => this.call('raise', id));
  }

  // back to where it was before the first dock
  async release() {
    if (!this.docked) return { ok: true };
    const { id } = this.docked;
    this.docked = null;
    const orig = this.original.get(id);
    this.original.delete(id);
    if (!orig) return { ok: true };
    return this._queue(() => this.call('move', id, orig));
  }

  state() {
    return this.docked ? { sourceId: this.docked.sourceId } : null;
  }

  stop() {
    if (this.win) this.win.stop();
  }
}

module.exports = { Dock, windowId, screenRect, MAC_SCRIPT, WIN_SCRIPT };
