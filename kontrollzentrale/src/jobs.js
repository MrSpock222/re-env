// Turns the "Neue Analyse" form into re_start.py command lines. re_start.py keeps every rule
// (modes, scope, blocked hosts, authorization, trusted list); this only maps the form to its
// options, so the app and the command line start exactly the same analyses.
const MODES = ['static', 'dynamic', 'auto'];
const WEB = ['passive', 'active', 'auto'];
const EFFORTS = ['low', 'medium', 'high', 'xhigh', 'max'];

function isUrl(s) {
  return /^https?:\/\//i.test(String(s || ''));
}

function common(spec) {
  const a = [];
  const goal = String(spec.goal || '').trim();
  if (goal) a.push('--goal', goal);
  if (spec.model) a.push('--model', String(spec.model));
  if (EFFORTS.includes(spec.effort)) a.push('--effort', spec.effort);
  a.push('--no-browser');
  if (spec.skipPreflight) a.push('--no-preflight');
  return a;
}

function scopeArgs(list) {
  const a = [];
  for (const h of list || []) {
    const v = String(h || '').trim();
    if (v) a.push('--scope', v);
  }
  return a;
}

// -> [{label, target, args}] ; throws Error with a message for the form
function buildJobs(spec) {
  const targets = (spec.targets || []).filter((t) => t && t.path);
  if (!targets.length) throw new Error('Kein Ziel: Datei, Ordner oder Link hinzufügen.');
  const files = targets.filter((t) => t.kind === 'file');
  const urls = targets.filter((t) => t.kind === 'url');
  const jobs = [];
  const mode = MODES.includes(spec.mode) ? spec.mode : 'static';
  const web = WEB.includes(spec.web) ? spec.web : 'passive';

  if (files.length) {
    const fileOpts = ['--mode', mode];
    if (spec.own) fileOpts.push('--own');
    if (spec.own && mode !== 'static') {
      fileOpts.push(...scopeArgs(spec.scope));
      fileOpts.push(spec.autoApprove === false ? '--no-auto-approve' : '--auto-approve');
    }
    if (spec.history === false) fileOpts.push('--no-history');
    const together = spec.grouping !== 'each' && files.length > 1;
    if (together) {
      const main = files.find((f) => f.path === spec.main) || files[0];
      const extras = files.filter((f) => f !== main).flatMap((f) => ['--with', f.path]);
      const name = spec.name ? ['--name', String(spec.name)] : [];
      jobs.push({ label: `${main.name || main.path} (+${files.length - 1})`, target: main.path,
        args: [main.path, ...fileOpts, ...extras, ...name, ...common(spec)] });
    } else {
      for (const f of files) {
        const name = spec.name && files.length === 1 ? ['--name', String(spec.name)] : [];
        jobs.push({ label: f.name || f.path, target: f.path, args: [f.path, ...fileOpts, ...name, ...common(spec)] });
      }
    }
  }
  if (urls.length) {
    if (!spec.authorized) throw new Error('Für Websites bestätigen: Das Ziel gehört dir, oder du darfst es schriftlich testen.');
    for (const u of urls) {
      if (!isUrl(u.path)) throw new Error(`${u.path} ist kein http(s)-Link.`);
      const name = spec.name && urls.length === 1 && !files.length ? ['--name', String(spec.name)] : [];
      jobs.push({ label: u.name || u.path, target: u.path,
        args: [u.path, '--web', web, '--authorized', ...scopeArgs(spec.webScope), ...name, ...common(spec)] });
    }
  }
  return jobs;
}

// re_start.py prints "@kz task=<id>" when it created the task (RE_ENV_KZ=1)
function taskFromLine(line) {
  const m = /^@kz task=(\d+)/.exec(line) || /\btask (\d+) started for\b/.exec(line);
  return m ? m[1] : null;
}

module.exports = { buildJobs, taskFromLine, isUrl };
