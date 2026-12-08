"""re-tools: a small MCP server that gives Claude one interface to the usual
static-analysis tools (Detect It Easy, capa, FLOSS, YARA, radare2, LIEF, ...).

Runs the same on Linux (cloud), Windows and macOS. Every call is appended to a
plain-text live log so a person can follow along in a second window:
  Windows:  Get-Content -Wait $HOME\\re-env\\claude-live.log
  macOS/Linux:  tail -f ~/re-env/claude-live.log
Override the log path with RE_ENV_LOG.

Start: python re_mcp.py   (stdio transport; register it with `claude mcp add`).
"""

from __future__ import annotations

import functools
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

from mcp.server.fastmcp import FastMCP

HOME_DIR = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
LOG_PATH = Path(os.environ.get("RE_ENV_LOG", HOME_DIR / "claude-live.log"))
MAX_TEXT = 60_000  # keep tool answers inside a sane context budget

# Portable tool folders from the Windows/macOS installers (radare2 for r2pipe).
for _extra in (HOME_DIR / "radare2" / "bin", HOME_DIR / "radare2"):
    if (_extra / "radare2.exe").is_file() or (_extra / "radare2").is_file():
        os.environ["PATH"] = f"{_extra}{os.pathsep}{os.environ.get('PATH', '')}"
        break

INSTRUCTIONS = """The user watches the analysis live on this machine. On macOS, bring the
window you are about to work in to the front with show_window: "ghidra" before you use
ghidra-live tools, "die" or "imhex" (with path) when you look at a file in Detect It
Easy or ImHex, "log" when you go back to re-tools analysis. Claude Code hooks installed
by re-env raise Ghidra Live and the log window automatically on each call as well.
Write interim findings with live_note so they appear in the log window."""

mcp = FastMCP("re-tools", instructions=INSTRUCTIONS, log_level="WARNING")


# ---------------------------------------------------------------- live log
def _log(line: str) -> None:
    try:
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        with LOG_PATH.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}  {line}\n")
    except OSError:
        pass


def _short(value: object, limit: int = 120) -> str:
    text = value if isinstance(value, str) else json.dumps(value, default=str)
    text = text.replace("\n", " ")
    return text if len(text) <= limit else text[: limit - 3] + "..."


def logged(fn):
    """Write every tool call and the first line of its answer to the live log."""

    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        _log(f"> {fn.__name__}({_short(kwargs)})")
        start = time.time()
        try:
            result = fn(*args, **kwargs)
        except Exception as exc:  # report, never crash the server
            result = f"ERROR: {type(exc).__name__}: {exc}"
        first = _short(result.splitlines()[0] if result else "(empty)", 160)
        _log(f"  = {first}  [{time.time() - start:.1f}s]")
        return result

    return wrapper


def _clip(text: str) -> str:
    if len(text) <= MAX_TEXT:
        return text
    return text[:MAX_TEXT] + f"\n... [truncated, {len(text) - MAX_TEXT} more chars]"


def _file(path: str) -> Path:
    p = Path(path).expanduser().resolve()
    if not p.is_file():
        raise FileNotFoundError(f"not a file: {p}")
    return p


def _entropy(data: bytes) -> float:
    if not data:
        return 0.0
    counts = [0] * 256
    for b in data:
        counts[b] += 1
    n = len(data)
    return -sum(c / n * math.log2(c / n) for c in counts if c)


def _run(cmd: list[str], timeout: int) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          encoding="utf-8", errors="replace")


# ---------------------------------------------------------------- tools
@mcp.tool()
@logged
def live_note(text: str) -> str:
    """Write a short note (e.g. an interim finding, in the user's language) to the live log."""
    _log(f"# {text}")
    return "noted"


@mcp.tool()
@logged
def show_window(app: str, path: str = "", network: bool = False) -> str:
    """Bring a GUI window to the front so the user can watch. `app`: "ghidra"
    (Ghidra Live; macOS starts it from its desktop launcher if not running), "log" (the
    Claude RE-Protokoll window), "die" or "imhex" (opens `path` in that app when given).
    Windows: the tools open in the workspace window, a Windows Sandbox without network on
    the right of the screen (opened if needed); there also "x64dbg", "x32dbg", "procmon",
    "procexp" and "explorer" (the folder of copied files). x64dbg runs `path` inside the
    sandbox, so use it only when the user asked for dynamic analysis.
    network=True: the sandbox needs network for this step (e.g. a tool that downloads
    symbols). Granted only for files the user put on the trusted list (their own); the
    sandbox restarts with network and drops it again later. Leave it False otherwise."""
    if sys.platform == "win32":
        ws = HOME_DIR / "workspace.py"
        if not ws.is_file():
            return f"{ws} is missing: run install-windows.ps1 again"
        args = [sys.executable, str(ws), "show", app]
        if path:
            args.append(str(_file(path)))
        if network:
            args.append("--network")
        r = _run(args, 300)
        return (r.stdout.strip() or r.stderr.strip() or "done")
    script = HOME_DIR / "re-focus.sh"
    if sys.platform != "darwin":
        return "show_window works on Windows and macOS only"
    if not script.is_file():
        return f"{script} is missing: run install-macos.sh again"
    args = ["bash", str(script), "--start", app]
    if path:
        args.append(str(_file(path)))
    r = _run(args, 60)
    return (r.stdout.strip() or r.stderr.strip() or "done")


@mcp.tool()
@logged
def file_info(path: str) -> str:
    """Hashes, size, entropy and a LIEF summary (format, arch, sections with entropy,
    imports, exports, signature, overlay, debug/PDB info) of a PE, ELF or Mach-O file."""
    p = _file(path)
    data = p.read_bytes()
    out = {
        "path": str(p),
        "size": len(data),
        "md5": hashlib.md5(data).hexdigest(),
        "sha256": hashlib.sha256(data).hexdigest(),
        "entropy": round(_entropy(data), 3),
    }
    try:
        import lief

        lief.logging.disable()
        b = lief.parse(str(p))
        if b is not None:
            out["format"] = str(b.format).split(".")[-1]
            out["entrypoint"] = hex(b.entrypoint)
            out["sections"] = [
                {"name": s.name, "vaddr": hex(s.virtual_address), "size": s.size,
                 "entropy": round(s.entropy, 3)} for s in b.sections
            ]
            if isinstance(b, lief.PE.Binary):
                out["machine"] = str(b.header.machine).split(".")[-1]
                out["timestamp"] = b.header.time_date_stamps
                out["imports"] = {i.name: len(i.entries) for i in b.imports}
                out["exports"] = len(b.exported_functions)
                out["signed"] = b.has_signatures
                out["overlay_size"] = len(bytes(b.overlay))
                out["tls_callbacks"] = [hex(c) for c in (b.tls.callbacks if b.has_tls else [])]
                out["debug"] = [
                    {"type": str(d.type).split(".")[-1],
                     "pdb": getattr(d, "filename", None)} for d in b.debug
                ]
            else:
                out["imported_functions"] = len(b.imported_functions)
                out["exported_functions"] = len(b.exported_functions)
    except ImportError:
        out["lief"] = "not installed"
    return _clip(json.dumps(out, indent=1, default=str))


def _diec() -> Path | None:
    """The diec console tool of a Detect It Easy app/portable install. Used when the
    die-python engine is missing (it has no Apple Silicon build)."""
    cands = [os.environ.get("DIEC"), shutil.which("diec"),
             HOME_DIR / "apps" / "die.app" / "Contents" / "MacOS" / "diec",
             *sorted((HOME_DIR / "apps").glob("*.app/Contents/MacOS/diec")),
             HOME_DIR / "die" / "diec.exe", HOME_DIR / "die" / "diec",
             Path("/Applications/die.app/Contents/MacOS/diec")]
    for c in cands:
        if c and Path(c).is_file() and os.access(c, os.X_OK):
            return Path(c)
    return None


def _die_lines(doc: dict) -> str:
    lines = []
    for d in doc.get("detects", []):
        lines.append(f"[{d.get('filetype')}]")
        lines += [f"  {v.get('string')}" for v in d.get("values", [])]
    return "\n".join(lines) or "no detections"


@mcp.tool()
@logged
def detect_it_easy(path: str, deep: bool = True) -> str:
    """Detect It Easy: compiler, linker, packer, protector and installer signatures."""
    target = str(_file(path))
    try:
        import die
    except ImportError:
        die = None
    if die is not None:
        flags = die.ScanFlags.RESULT_AS_JSON
        if deep:
            flags |= die.ScanFlags.DEEP_SCAN | die.ScanFlags.HEURISTIC_SCAN
        res = die.scan_file(target, flags, str(die.database_path))
        return _die_lines(json.loads(res or "{}"))

    exe = _diec()
    if exe is None:
        return ("Detect It Easy is not available: the die-python module is missing "
                "(no Apple Silicon build) and no diec was found. Install the Detect It "
                "Easy app to ~/re-env/apps/die.app or set DIEC to the diec binary.")
    cmd = [str(exe), "-j"] + (["-d", "-u"] if deep else [])
    # Point diec at the signature database next to it (app bundle or portable zip).
    for db in (exe.parent.parent / "Resources" / "db", exe.parent / "db"):
        if db.is_dir():
            cmd += ["-D", str(db)]
            break
    r = _run(cmd + [target], 300)
    out = r.stdout.strip()
    try:
        return _die_lines(json.loads(out[out.index("{"):]))
    except ValueError:  # no JSON (old diec): hand back the plain output
        if r.returncode != 0 and not out:
            return f"diec failed ({r.returncode}): {r.stderr[-2000:]}"
        return _clip(out or "no detections")


def _capa_rules() -> Path | None:
    for c in [os.environ.get("CAPA_RULES"), HOME_DIR / "capa-rules",
              "/opt/re-env/capa-rules", "/mnt/project-files/tools/re-env/capa-rules"]:
        if c and Path(c).is_dir():
            return Path(c)
    return None


def _capa_sigs() -> Path:
    """FLIRT signatures for library detection; capa refuses PE files without a sigs dir.
    An empty directory works too (no library function names, everything else intact)."""
    for c in [os.environ.get("CAPA_SIGS"), HOME_DIR / "capa-sigs", "/opt/re-env/capa-sigs"]:
        if c and Path(c).is_dir():
            return Path(c)
    empty = HOME_DIR / "capa-sigs-empty"
    empty.mkdir(parents=True, exist_ok=True)
    return empty


@mcp.tool()
@logged
def capa(path: str, timeout_s: int = 900) -> str:
    """capa: which capabilities (crypto, anti-debug, network, persistence, ...) the
    code implements, with namespaces and ATT&CK ids. Can take minutes on big files."""
    rules = _capa_rules()
    if rules is None:
        return ("capa rules not found. Put the capa-rules folder at ~/re-env/capa-rules "
                "or set CAPA_RULES.")
    r = _run([sys.executable, "-m", "capa.main", "-q", "-j", "-r", str(rules),
              "-s", str(_capa_sigs()), str(_file(path))], timeout_s)
    if r.returncode != 0:
        return f"capa failed ({r.returncode}): {r.stderr[-2000:]}"
    doc = json.loads(r.stdout)
    rows = []
    for name, rule in sorted(doc.get("rules", {}).items()):
        meta = rule.get("meta", {})
        attack = ",".join(a.get("id", "") for a in meta.get("attack", []))
        rows.append(f"{meta.get('namespace', '-')}: {name}"
                    f" ({len(rule.get('matches', []))}x){' ' + attack if attack else ''}")
    return _clip(f"{len(rows)} capabilities\n" + "\n".join(rows))


@mcp.tool()
@logged
def floss(path: str, min_length: int = 6, include_static: bool = False,
          timeout_s: int = 900) -> str:
    """FLOSS: deobfuscated strings (decoded, stack and tight strings; static ones
    only when include_static). Use strings() for a fast plain scan."""
    only = [] if include_static else ["--only", "decoded", "stack", "tight"]
    r = _run([sys.executable, "-m", "floss.main", "-q", "-j", "-n", str(min_length),
              *only, "--", str(_file(path))], timeout_s)
    if r.returncode != 0:
        return f"floss failed ({r.returncode}): {r.stderr[-2000:]}"
    doc = json.loads(r.stdout).get("strings", {})
    parts = []
    for kind, items in doc.items():
        if not items:
            continue
        parts.append(f"## {kind} ({len(items)})")
        parts += [s.get("string", "") for s in items]
    return _clip("\n".join(parts) or "no deobfuscated strings found")


@mcp.tool()
@logged
def strings(path: str, min_length: int = 6, pattern: str = "", offset: int = 0,
            limit: int = 400) -> str:
    """ASCII and UTF-16LE strings with file offsets. `pattern` is an optional regex
    filter (case-insensitive); page with offset/limit."""
    data = _file(path).read_bytes()
    rx = re.compile(pattern, re.I) if pattern else None
    found = []
    for enc, regex in (("a", rb"[\x20-\x7e]{%d,}" % min_length),
                       ("u", rb"(?:[\x20-\x7e]\x00){%d,}" % min_length)):
        for m in re.finditer(regex, data):
            s = m.group().decode("utf-16le" if enc == "u" else "ascii")
            if rx is None or rx.search(s):
                found.append((m.start(), enc, s))
    found.sort()
    page = found[offset: offset + limit]
    body = "\n".join(f"{o:#010x} {e} {s[:300]}" for o, e, s in page)
    return _clip(f"{len(found)} matches, showing {offset}-{offset + len(page)}\n{body}")


@mcp.tool()
@logged
def hexdump(path: str, offset: int = 0, length: int = 256) -> str:
    """Hex + ASCII dump of up to 4096 bytes starting at a file offset."""
    with _file(path).open("rb") as f:
        f.seek(offset)
        data = f.read(min(length, 4096))
    rows = []
    for i in range(0, len(data), 16):
        chunk = data[i:i + 16]
        hx = " ".join(f"{b:02x}" for b in chunk)
        asc = "".join(chr(b) if 32 <= b < 127 else "." for b in chunk)
        rows.append(f"{offset + i:08x}  {hx:<47}  {asc}")
    return "\n".join(rows)


@mcp.tool()
@logged
def entropy_map(path: str, block_size: int = 4096, threshold: float = 7.2) -> str:
    """Entropy per block; lists runs of blocks above `threshold` (packed, compressed
    or encrypted data typically sits above 7.2)."""
    data = _file(path).read_bytes()
    runs, start = [], None
    for off in range(0, len(data), block_size):
        hot = _entropy(data[off:off + block_size]) >= threshold
        if hot and start is None:
            start = off
        if not hot and start is not None:
            runs.append((start, off))
            start = None
    if start is not None:
        runs.append((start, len(data)))
    lines = [f"{a:#010x}-{b:#010x} ({b - a} bytes)" for a, b in runs]
    return f"overall {_entropy(data):.3f}; {len(runs)} high-entropy runs\n" + "\n".join(lines)


SIGNATURES = {
    b"MZ": "PE",b"\x7fELF": "ELF", b"PK\x03\x04": "ZIP", b"\x1f\x8b\x08": "gzip",
    b"\x28\xb5\x2f\xfd": "zstd", b"\xfd7zXZ\x00": "xz", b"7z\xbc\xaf\x27\x1c": "7z",
    b"\x89PNG\r\n\x1a\n": "PNG", b"%PDF-": "PDF", b"SQLite format 3\x00": "SQLite",
    b"\xca\xfe\xba\xbe": "Mach-O fat", b"\xcf\xfa\xed\xfe": "Mach-O 64",
    b"<!DOCTYPE html": "HTML", b"wOF2": "WOFF2",
}


@mcp.tool()
@logged
def find_embedded(path: str, limit: int = 300) -> str:
    """Offsets of embedded files (PE, ELF, ZIP, gzip, zstd, xz, 7z, PNG, PDF, SQLite,
    Mach-O, HTML, WOFF2). Uses binwalk too when it is installed."""
    data = _file(path).read_bytes()
    hits = []
    for sig, name in SIGNATURES.items():
        for m in re.finditer(re.escape(sig), data):
            if name == "PE":  # "MZ" alone is noise: require a valid PE header
                o = m.start()
                lfanew = int.from_bytes(data[o + 0x3c:o + 0x40], "little")
                if data[o + lfanew:o + lfanew + 4] != b"PE\0\0":
                    continue
            hits.append((m.start(), name))
    hits.sort()
    text = f"{len(hits)} signature hits\n" + "\n".join(
        f"{o:#010x} {n}" for o, n in hits[:limit])
    if shutil.which("binwalk"):
        r = _run(["binwalk", str(_file(path))], 300)
        text += "\n\n## binwalk\n" + r.stdout
    return _clip(text)


@mcp.tool()
@logged
def yara_scan(path: str, rules: str) -> str:
    """Scan a file with YARA. `rules` is either rule source text or a path to a .yar file."""
    import yara

    try:  # long rule text makes Path.is_file() raise (name too long / invalid chars)
        is_path = "\n" not in rules and Path(rules).expanduser().is_file()
    except (OSError, ValueError):
        is_path = False
    compiled = (yara.compile(filepath=str(Path(rules).expanduser())) if is_path
                else yara.compile(source=rules))
    out = []
    for m in compiled.match(str(_file(path)), timeout=300):
        out.append(f"{m.rule} {m.tags}")
        for s in m.strings[:20]:
            for inst in s.instances[:5]:
                out.append(f"  {s.identifier} @ {inst.offset:#x}: {bytes(inst.matched_data)[:60]!r}")
    return "\n".join(out) or "no matches"


@mcp.tool()
@logged
def radare2(path: str, commands: list[str], analyze: bool = True) -> str:
    """Run radare2 commands on a file (read-only, sandboxed), e.g. ["iI", "afl~main",
    "pdf @ main", "izz~http"]. `analyze` runs `aaa` first (slow on big binaries)."""
    import r2pipe

    if not shutil.which("radare2") and not shutil.which("r2"):
        return "radare2 is not installed"
    # A list keeps the path in one piece: r2pipe splits a plain string at spaces
    # (it treats the rest as program arguments), so "test reverse/a.exe" failed.
    r2 = r2pipe.open([str(_file(path))], flags=["-2"])  # read-only unless -w
    try:
        r2.cmd("e cfg.sandbox=true")  # after open: blocks shell, network and file writes
        if analyze:
            r2.cmd("aaa")
        out = []
        for c in commands[:20]:
            if c.lstrip().startswith("!"):
                out.append(f"$ {c}\n(shell commands are blocked)")
                continue
            out.append(f"$ {c}\n{r2.cmd(c)}")
        return _clip("\n".join(out))
    finally:
        r2.quit()


@mcp.tool()
@logged
def compare_binaries(path_a: str, path_b: str) -> str:
    """Compare two builds (e.g. dev vs. obfuscated release): size, entropy, sections,
    imports and how many printable strings they share."""
    import lief

    lief.logging.disable()

    def facts(p: Path):
        data = p.read_bytes()
        b = lief.parse(str(p))
        secs = {s.name: (s.size, round(s.entropy, 2)) for s in b.sections} if b else {}
        imps = set()
        if b is not None:
            imps = {f.name for f in b.imported_functions}
        strs = set(re.findall(rb"[\x20-\x7e]{8,}", data))
        return data, secs, imps, strs

    a, b = _file(path_a), _file(path_b)
    da, sa, ia, ta = facts(a)
    db, sb, ib, tb = facts(b)
    lines = [f"size {len(da)} -> {len(db)}; entropy {_entropy(da):.3f} -> {_entropy(db):.3f}",
             "sections (size, entropy):"]
    for name in sorted(set(sa) | set(sb)):
        lines.append(f"  {name:<10} {sa.get(name, '-')} -> {sb.get(name, '-')}")
    lines.append(f"imports: {len(ia)} -> {len(ib)}; only in A: {sorted(ia - ib)[:30]}; "
                 f"only in B: {sorted(ib - ia)[:30]}")
    lines.append(f"strings (>=8 chars): {len(ta)} -> {len(tb)}; shared {len(ta & tb)}")
    return _clip("\n".join(lines))


@mcp.tool()
def where_is_everything() -> str:
    """Paths of the installed tools (Ghidra, capa rules, live log) on this machine."""
    return json.dumps({
        "live_log": str(LOG_PATH),
        "capa_rules": str(_capa_rules()),
        "capa_sigs": str(_capa_sigs()),
        "ghidra": os.environ.get("GHIDRA_INSTALL_DIR"),
        "diec": str(_diec()),
        "radare2": shutil.which("radare2") or shutil.which("r2"),
        "binwalk": shutil.which("binwalk"),
        "python": sys.executable,
    }, indent=1)


if __name__ == "__main__":
    _log("--- re-tools started ---")
    mcp.run()
