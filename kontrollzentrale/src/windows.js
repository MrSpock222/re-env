// Which captured window is which tool. Window titles differ between Windows and macOS and
// between tool versions, so every rule is a list of patterns; the first match wins.
const TOOLS = [
  { key: 'ghidra', label: 'Ghidra', match: [/CodeBrowser/i, /^Ghidra\b(?!.*\(Claude\))/i, /Ghidra:.*Live/i],
    skip: [/Ghidra Live \(Claude\)/i] },
  { key: 'sandbox', label: 'Sandbox', match: [/^Windows Sandbox/i, /^Windows-Sandbox/i] },
  { key: 'imhex', label: 'ImHex', match: [/ImHex/i] },
  { key: 'die', label: 'Detect It Easy', match: [/Detect It Easy/i, /^DiE\b/i, /^die\s+v?\d/i] },
  { key: 'x64dbg', label: 'x64dbg', match: [/x64dbg/i, /x32dbg/i] },
  { key: 'procmon', label: 'Procmon', match: [/Process Monitor/i] },
  { key: 'procexp', label: 'Process Explorer', match: [/Process Explorer/i] },
];

// Tools that run inside the Windows Sandbox: on Windows their picture is the sandbox window.
const IN_SANDBOX = new Set(['die', 'imhex', 'x64dbg', 'x32dbg', 'procmon', 'procexp', 'explorer']);

function classify(name = '') {
  for (const t of TOOLS) {
    if (t.skip && t.skip.some((r) => r.test(name))) return null;
    if (t.match.some((r) => r.test(name))) return t.key;
  }
  return null;
}

function label(key) {
  const t = TOOLS.find((x) => x.key === key);
  return t ? t.label : key;
}

// The window key that shows `tool` on this platform (Windows: sandbox tools -> sandbox).
function windowFor(tool, platform) {
  if (!tool) return null;
  if (tool === 'x32dbg') tool = 'x64dbg';
  if (platform === 'windows' && IN_SANDBOX.has(tool)) return 'sandbox';
  return tool;
}

module.exports = { TOOLS, classify, label, windowFor, IN_SANDBOX };
