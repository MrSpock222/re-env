"""Ghidra Live follows the agents: the CodeBrowser jumps to what Claude works on.

Claude Code PostToolUse hook (installed by install-windows.ps1 / install-macos.sh for
mcp__ghidra-live__* tools). After a Ghidra Live call that names a function or an
address (decompile_function, list_xrefs, rename_*, set_*, disassemble, read_bytes,
gen_callgraph), it tells Ghidra Live to open that program in the GUI and go there, so the
person watching sees the same function the agent is reading or changing. re-tools radare2
calls that seek to an address or function (`pdf @ main`, `s 0x140001000`, `pd 20 @ fcn.1400...`)
move Ghidra there too when the same file is imported in Ghidra Live. Works for this
Claude session and for every ARTEX agent run of artex-claude (they use the same hooks).

The hook only starts a short background process and returns at once, so it never slows
a tool call down; errors are written to ~/re-env/logs/ghidra-follow.log and ignored.
Turn it off: create ~/re-env/follow-off (or ~/re-env/focus-off for all window hooks).

Usage:  python ghidra_follow.py hook                       (reads the hook event on stdin)
        python ghidra_follow.py goto BINARY TARGET [function|address]
Environment: GHIDRA_LIVE_URL (default http://127.0.0.1:8765/mcp)
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
URL = os.environ.get("GHIDRA_LIVE_URL", "http://127.0.0.1:8765/mcp")
LOG = ROOT / "logs" / "ghidra-follow.log"
PREFIX = "mcp__ghidra-live__"
# tool -> argument that names the function or address
TARGET_ARG = {
    "decompile_function": "name_or_address",
    "list_xrefs": "name_or_address",
    "rename_function": "new_name",
    "rename_variable": "function_name_or_address",
    "set_variable_type": "function_name_or_address",
    "set_function_prototype": "function_name_or_address",
    "set_comment": "target",
    "disassemble": "address",
    "read_bytes": "address",
    "gen_callgraph": "function_name",
}
ADDRESS = re.compile(r"^(0x)?[0-9a-fA-F]{4,16}$")
R2_SEEK = re.compile(r"(?:@\s*|^s\s+)([A-Za-z0-9_.:$]+)\s*$")
R2_PATH = "mcp__re-tools__radare2"


def r2_target(cmds) -> tuple[str, str] | None:
    """(target, type) of the last seek in radare2 commands, or None."""
    if isinstance(cmds, str):
        cmds = [cmds]
    for c in reversed([x for x in cmds or [] if isinstance(x, str)]):
        for part in reversed(c.split(";")):
            m = R2_SEEK.search(part.strip())
            if not m:
                continue
            t = m.group(1)
            if t.startswith("sym.imp.") or t.startswith("str.") or t.startswith("section."):
                return None
            if t.startswith("fcn.") or t.startswith("loc."):
                t = "0x" + t.split(".", 1)[1]
            elif t in ("entry0", "entry"):
                t = "entry"
            elif t.startswith("sym."):
                t = t[4:]
            return t, "address" if ADDRESS.match(t) else "function"
    return None


def log(msg: str) -> None:
    try:
        LOG.parent.mkdir(parents=True, exist_ok=True)
        with open(LOG, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def target_of(name: str, inp: dict) -> tuple[str, str, str] | None:
    """(binary, target, target_type) for a Ghidra Live call, or None."""
    if name == R2_PATH and isinstance(inp, dict) and isinstance(inp.get("path"), str):
        t = r2_target(inp.get("commands"))
        # the binary is resolved by file name in Ghidra Live ("@file:" prefix, see _goto)
        return ("@file:" + Path(inp["path"]).name, *t) if t else None
    if not name.startswith(PREFIX) or not isinstance(inp, dict):
        return None
    tool = name[len(PREFIX):]
    arg = TARGET_ARG.get(tool)
    binary = inp.get("binary_name")
    if not arg or not isinstance(binary, str) or not binary:
        return None
    target = inp.get(arg)
    if tool == "rename_function" and not target:
        target = inp.get("name_or_address")
    if isinstance(target, list):
        target = target[0] if target else ""
    if not isinstance(target, str) or not target.strip():
        return None
    target = target.strip()
    return binary, target, "address" if ADDRESS.match(target) else "function"


def hook() -> None:
    if (ROOT / "follow-off").exists() or (ROOT / "focus-off").exists():
        return
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return
    t = target_of(ev.get("tool_name") or "", ev.get("tool_input") or {})
    if not t:
        return
    kw = {"stdin": subprocess.DEVNULL, "stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
    if os.name == "nt":
        kw["creationflags"] = subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS
    else:
        kw["start_new_session"] = True
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "goto", *t], **kw)


async def _goto(binary: str, target: str, kind: str) -> str:
    from mcp import ClientSession
    from mcp.client.streamable_http import streamablehttp_client

    async with streamablehttp_client(URL) as (read, write, _):
        async with ClientSession(read, write) as s:
            await s.initialize()
            if binary.startswith("@file:"):
                # a radare2 call names a file: find the same file among Ghidra's programs
                fname = binary[6:].lower()
                lst = await s.call_tool("list_project_binaries", {})
                names = []
                if not lst.isError and lst.content:
                    try:
                        data = json.loads(lst.content[0].text)
                        items = data.get("programs") or data.get("binaries") or []
                        names = [p.get("name") if isinstance(p, dict) else str(p) for p in items]
                    except ValueError:
                        names = []
                hit = next((n for n in names if n and (n.lstrip("/").lower() == fname
                            or n.lstrip("/").lower().startswith(fname + "-"))), "")
                if not hit:
                    return f"{fname} is not imported in Ghidra Live"
                binary = hit
            args = {"binary_name": binary, "target": target, "target_type": kind}
            r = await s.call_tool("goto", args)
            if r.isError:
                # open it in the GUI only when it is not open yet (never a second window), then retry
                o = await s.call_tool("list_open_programs", {})
                opened = json.loads(o.content[0].text).get("programs", []) if not o.isError and o.content else []
                short = binary.lstrip("/")
                if not any(short in (p.get("name"), (p.get("path") or "").lstrip("/")) for p in opened):
                    await s.call_tool("open_program_in_gui", {"binary_name": binary})
                    r = await s.call_tool("goto", args)
            text = " ".join(getattr(c, "text", "") for c in r.content)
            return ("error: " if r.isError else "") + " ".join(text.split())[:200]


def focus_event(binary: str, target: str) -> None:
    """Tells the Kontrollzentrale that Ghidra moves now (its live view switches to Ghidra)."""
    try:
        f = ROOT / "logs" / "focus.jsonl"
        f.parent.mkdir(parents=True, exist_ok=True)
        with open(f, "a", encoding="utf-8") as fh:
            fh.write(json.dumps({"t": time.time(), "tool": "ghidra", "file": binary.lstrip("/@"), "target": target}) + "\n")
    except OSError:
        pass


def goto(binary: str, target: str, kind: str = "function") -> None:
    focus_event(binary, target)
    try:
        res = asyncio.run(asyncio.wait_for(_goto(binary, target, kind), 30))
        log(f"{binary} {kind} {target}: {res}")
    except Exception as e:  # noqa: BLE001  (Ghidra Live down, program not imported, ...)
        log(f"{binary} {kind} {target}: {type(e).__name__}: {e}")


def main() -> None:
    a = sys.argv[1:]
    try:
        if a[:1] == ["hook"]:
            hook()
        elif a[:1] == ["goto"] and len(a) >= 3:
            goto(a[1], a[2], a[3] if len(a) > 3 else "function")
        else:
            print(__doc__)
    except Exception as e:  # noqa: BLE001  a hook must never break the tool call
        log(f"{a[:1]}: {e}")


if __name__ == "__main__":
    main()
