// Where the re-env suite lives on this computer and how to run its Python.
const fs = require('fs');
const os = require('os');
const path = require('path');

const WIN = process.platform === 'win32';
const MAC = process.platform === 'darwin';

function root() {
  return process.env.RE_ENV_HOME || path.join(os.homedir(), 're-env');
}

function python(r = root()) {
  const venv = WIN ? path.join(r, 'venv', 'Scripts', 'python.exe') : path.join(r, 'venv', 'bin', 'python');
  if (fs.existsSync(venv)) return venv;
  return WIN ? 'python' : 'python3';
}

// The installed bridge next to re_start.py wins; the copy inside the app is the fallback
// for a suite installed before the app existed (it imports re_start from the suite).
function bridgeScript(resourcesDir, r = root()) {
  const installed = path.join(r, 'control_bridge.py');
  if (fs.existsSync(installed)) return installed;
  return path.join(resourcesDir, 'control_bridge.py');
}

function paths(r = root()) {
  return {
    root: r,
    protokoll: path.join(r, 'claude-live.log'),
    launcherLog: path.join(r, 'logs', 'artex-claude-launcher.log'),
    followLog: path.join(r, 'logs', 'ghidra-follow.log'),
    focusLog: path.join(r, 'logs', 'focus.jsonl'),
    runs: path.join(r, 'artex-claude', 'runs'),
    embedMark: path.join(r, 'kz-embed'),
    reStart: path.join(r, 're_start.py'),
    downloads: path.join(r, 'downloads'),
    tasks: path.join(r, 'artex', 'data', 'tasks'),
  };
}

// Apps started from Finder get a bare PATH (/usr/bin:/bin:...): no Homebrew, no docker. Take
// the login shell's PATH once, and add the usual places in case the shell does not answer.
function fixPath() {
  if (WIN) return;
  const extra = ['/opt/homebrew/bin', '/opt/homebrew/sbin', '/usr/local/bin', '/Applications/Docker.app/Contents/Resources/bin',
    path.join(os.homedir(), '.docker', 'bin'), path.join(os.homedir(), '.local', 'bin'), path.join(os.homedir(), '.claude', 'local')];
  let fromShell = '';
  try {
    const { execFileSync } = require('child_process');
    const out = execFileSync(process.env.SHELL || '/bin/zsh', ['-ilc', 'printf "__KZ__%s__KZ__" "$PATH"'],
      { encoding: 'utf8', timeout: 4000, stdio: ['ignore', 'pipe', 'ignore'] });
    const m = /__KZ__(.*)__KZ__/.exec(out);
    if (m) fromShell = m[1];
  } catch { /* no login shell answer: the list above */ }
  const parts = [...fromShell.split(':'), ...(process.env.PATH || '').split(':'), ...extra].filter(Boolean);
  process.env.PATH = [...new Set(parts)].join(':');
}

module.exports = { WIN, MAC, root, python, bridgeScript, paths, fixPath };
