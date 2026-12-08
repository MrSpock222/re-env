"""re-env workspace window: one place on the right of the screen where the analysis tools
come up while Claude works, live and interactive.

Windows: a Windows Sandbox window (no network, re-env tools mapped read-only), docked on
the right half of the screen the first time it opens; resize or move it as you like
afterwards. When Claude uses a tool on a file, the file is copied into the sandbox and
the matching GUI tool (Detect It Easy, ImHex, ...) opens with it, maximized and in front
inside the sandbox. Ghidra Live runs on the host (Claude drives it over MCP); it is placed
over the sandbox window, in the same spot, and brought to the front when Claude uses it.

macOS: there is no Windows Sandbox. The same tools (Detect It Easy, ImHex, Ghidra Live)
open in front through re-focus.sh and are placed on the right half of the screen.

  python workspace.py start                 open the workspace (Windows: the sandbox)
  python workspace.py show TOOL [FILE]      bring TOOL to the front, with FILE
                                            TOOL: die, imhex, x64dbg, x32dbg, procmon, procexp,
                                                  explorer (sandbox), ghidra, log (host)
  python workspace.py hook                  called with a tool call as JSON on stdin (Claude
                                            Code hook or the ARTEX launcher): picks the tool
  python workspace.py stop                  close the sandbox
  python workspace.py status

Touch ~/re-env/focus-off to turn the automatic part (hook) off.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
WS = ROOT / "workspace"
SHARE = WS / "share"
INBOX, OUTBOX, TARGETS = SHARE / "inbox", SHARE / "outbox", SHARE / "targets"
STATE = WS / "state.json"
WSB = WS / "re-env-workspace.wsb"
AGENT = Path(__file__).resolve().parent / "workspace-agent.ps1"
SANDBOX_TOOLS = {"die", "imhex", "x64dbg", "x32dbg", "procmon", "procexp", "explorer"}
# folders below ~/re-env mapped read-only into the sandbox (C:\re-env-ro\<name>)
SANDBOX_FOLDERS = ["die", "imhex", "x64dbg", "procmon", "procexp"]
MAX_TARGET = 512 << 20

# Claude tool -> workspace tool
HOOK_MAP = {
    "detect_it_easy": "die", "file_info": "die", "strings": "die", "floss": "die", "capa": "die",
    "entropy_map": "die", "find_embedded": "die", "yara_scan": "die", "compare_binaries": "die",
    "radare2": "die", "hexdump": "imhex",
}


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    WS.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st), encoding="utf-8")


# --------------------------------------------------------------------------- Windows
if os.name == "nt":
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    # Real pixels on every monitor; without this, scaled displays get wrong window positions.
    try:
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))  # PER_MONITOR_AWARE_V2
    except (AttributeError, OSError):
        pass
    EnumProc = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)

    def _title(h) -> str:
        n = user32.GetWindowTextLengthW(h)
        buf = ctypes.create_unicode_buffer(n + 1)
        user32.GetWindowTextW(h, buf, n + 1)
        return buf.value

    def _windows() -> list[tuple[int, str]]:
        out = []

        def cb(h, _):
            if user32.IsWindowVisible(h) and user32.GetWindowTextLengthW(h) > 0:
                out.append((h, _title(h)))
            return True

        user32.EnumWindows(EnumProc(cb), 0)
        return out

    def find_window(*needles: str) -> int | None:
        for h, t in _windows():
            if any(n.lower() in t.lower() for n in needles):
                return h
        return None

    def sandbox_window() -> int | None:
        for h, t in _windows():
            if t.strip().lower() == "windows sandbox" or t.lower().startswith("windows sandbox"):
                return h
        return None

    def work_area() -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(r), 0)  # SPI_GETWORKAREA
        return r.left, r.top, r.right, r.bottom

    def right_half() -> tuple[int, int, int, int]:
        l, t, r, b = work_area()
        mid = l + (r - l) // 2
        return mid, t, r - mid, b - t

    def rect_of(h) -> tuple[int, int, int, int]:
        r = wintypes.RECT()
        user32.GetWindowRect(h, ctypes.byref(r))
        return r.left, r.top, r.right - r.left, r.bottom - r.top

    def place(h, rect) -> None:
        user32.ShowWindow(h, 9)  # SW_RESTORE
        x, y, w, hh = rect
        user32.SetWindowPos(h, 0, x, y, w, hh, 0x0040)  # SWP_SHOWWINDOW

    def front(h) -> None:
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
        user32.keybd_event(0x12, 0, 0, 0)
        user32.keybd_event(0x12, 0, 2, 0)
        user32.SetForegroundWindow(h)

    def write_wsb() -> None:
        maps = []
        for name in SANDBOX_FOLDERS:
            src = ROOT / name
            if src.is_dir():
                maps.append((src, rf"C:\re-env-ro\{name}", True))
        maps.append((SHARE, r"C:\share", False))
        folders = "\n".join(
            f"    <MappedFolder><HostFolder>{h}</HostFolder><SandboxFolder>{s}</SandboxFolder>"
            f"<ReadOnly>{'true' if ro else 'false'}</ReadOnly></MappedFolder>" for h, s, ro in maps)
        WSB.write_text(f"""<Configuration>
  <Networking>Disable</Networking>
  <ClipboardRedirection>Enable</ClipboardRedirection>
  <PrinterRedirection>Disable</PrinterRedirection>
  <AudioInput>Disable</AudioInput>
  <VideoInput>Disable</VideoInput>
  <MemoryInMB>6144</MemoryInMB>
  <MappedFolders>
{folders}
  </MappedFolders>
  <LogonCommand>
    <Command>powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File C:\\share\\workspace-agent.ps1</Command>
  </LogonCommand>
</Configuration>
""", encoding="utf-8")

    def start() -> str:
        h = sandbox_window()
        if h:
            return "workspace already open"
        for d in (INBOX, OUTBOX, TARGETS):
            d.mkdir(parents=True, exist_ok=True)
        for f in INBOX.glob("*.json"):
            f.unlink(missing_ok=True)
        (OUTBOX / "status.json").unlink(missing_ok=True)
        shutil.copy2(AGENT, SHARE / "workspace-agent.ps1")
        write_wsb()
        exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsSandbox.exe"
        if not exe.exists():
            return "Windows Sandbox is not installed (Windows features: Windows Sandbox)"
        subprocess.Popen([str(exe), str(WSB)], creationflags=0x08000000)
        for _ in range(120):
            time.sleep(1)
            h = sandbox_window()
            if h:
                place(h, right_half())
                st = load_state()
                st["sandbox"] = int(h)
                save_state(st)
                break
        else:
            return "the sandbox window did not appear"
        for _ in range(180):
            if agent_status().get("status") == "ready":
                return "workspace open (right half of the screen; the sandbox has no network)"
            time.sleep(1)
        return "workspace window open; the agent inside has not reported yet"

    def stop() -> str:
        subprocess.run(["taskkill", "/IM", "WindowsSandboxRemoteSession.exe", "/F"], capture_output=True)
        subprocess.run(["taskkill", "/IM", "WindowsSandboxServer.exe", "/F"], capture_output=True)
        subprocess.run(["taskkill", "/IM", "WindowsSandboxClient.exe", "/F"], capture_output=True)
        return "workspace closed"

    def copy_in(path: str) -> str:
        p = Path(path)
        if not p.is_file():
            raise FileNotFoundError(path)
        if p.stat().st_size > MAX_TARGET:
            raise ValueError(f"{path} is larger than {MAX_TARGET >> 20} MB")
        h = hashlib.sha256(p.read_bytes()).hexdigest()[:10]
        TARGETS.mkdir(parents=True, exist_ok=True)
        dst = TARGETS / f"{h}-{p.name}"
        if not dst.exists():
            shutil.copy2(p, dst)
        return rf"C:\share\targets\{dst.name}"

    def show(tool: str, file: str = "", auto: bool = False) -> str:
        tool = tool.lower()
        if tool in ("ghidra", "log"):
            h = find_window("CodeBrowser", "Ghidra") if tool == "ghidra" else find_window("RE-Protokoll", "re-tools log")
            if not h:
                return f"{tool} window not found"
            st = load_state()
            if st.get(f"placed_{tool}") != int(h):
                sb = sandbox_window()
                place(h, rect_of(sb) if sb else right_half())
                st[f"placed_{tool}"] = int(h)
                save_state(st)
            front(h)
            return f"{tool} in front"
        if tool not in SANDBOX_TOOLS:
            return f"unknown tool {tool}"
        if not sandbox_window():
            if auto:
                return "workspace is not open (python workspace.py start)"
            msg = start()
            if not sandbox_window():
                return msg
        inner = copy_in(file) if file else ""
        INBOX.mkdir(parents=True, exist_ok=True)
        tmp = INBOX / f"{time.time_ns()}.tmp"
        tmp.write_text(json.dumps({"tool": tool, "file": inner}), encoding="utf-8")
        tmp.rename(tmp.with_suffix(".json"))
        front(sandbox_window())
        return f"{tool} in front in the workspace" + (f" with {Path(file).name}" if file else "")

    def agent_status() -> dict:
        try:
            return json.loads((OUTBOX / "status.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}

    def status() -> str:
        h = sandbox_window()
        return json.dumps({"sandbox_open": bool(h), "agent": agent_status() if h else {}})

# --------------------------------------------------------------------------- macOS
else:
    FOCUS = ROOT / "re-focus.sh"

    def _osascript(script: str) -> None:
        subprocess.run(["osascript", "-e", script], capture_output=True, timeout=20)

    def _right_half_front() -> None:
        # Places the frontmost window on the right half of the main screen (needs the
        # Accessibility permission for the app that runs this, asked for once).
        _osascript('''tell application "Finder" to set b to bounds of window of desktop
tell application "System Events"
  set p to first application process whose frontmost is true
  set w to (item 3 of b)
  set h to (item 4 of b)
  try
    set position of front window of p to {w / 2, 25}
    set size of front window of p to {w / 2, h - 25}
  end try
end tell''')

    def start() -> str:
        return "on macOS the tools open on the right half of the screen; nothing to start"

    def stop() -> str:
        return "nothing to stop on macOS"

    def show(tool: str, file: str = "", auto: bool = False) -> str:
        tool = tool.lower()
        if tool not in ("die", "imhex", "ghidra", "log"):
            return f"{tool}: not available as a workspace tool on macOS"
        args = ["bash", str(FOCUS), "--auto" if auto else "--start", tool] + ([file] if file else [])
        r = subprocess.run(args, capture_output=True, text=True, timeout=90, input="{}" if auto else None)
        time.sleep(1)
        if tool != "log":
            _right_half_front()
        return (r.stdout or r.stderr or "done").strip()

    def status() -> str:
        return json.dumps({"platform": "macOS", "focus_off": (ROOT / "focus-off").exists()})


# --------------------------------------------------------------------------- hook
def tool_for_call(name: str, inp: dict) -> tuple[str, str] | None:
    """(workspace tool, file) for a Claude tool call, or None."""
    if name.startswith(("mcp__ghidra-live__", "mcp__ghidra__")):
        return ("ghidra", "")
    if not name.startswith("mcp__re-tools__"):
        return None
    short = name.split("__", 2)[2]
    tool = HOOK_MAP.get(short)
    if not tool:
        return None
    path = ""
    for key in ("path", "file", "binary", "path_a", "a"):
        v = inp.get(key) if isinstance(inp, dict) else None
        if isinstance(v, str) and v:
            path = v
            break
    if path and not Path(path).is_file():
        path = ""
    return (tool, path)


def hook() -> str:
    if (ROOT / "focus-off").exists():
        return "focus off"
    try:
        ev = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        return "no tool call"
    pick = tool_for_call(ev.get("tool_name") or ev.get("name") or "", ev.get("tool_input") or ev.get("input") or {})
    if not pick:
        return "nothing to show"
    st = load_state()
    if st.get("last") == list(pick) and time.time() - st.get("last_t", 0) < 20:
        return "already in front"
    st.update(last=list(pick), last_t=time.time())
    save_state(st)
    return show(pick[0], pick[1], auto=True)


def main() -> None:
    a = sys.argv[1:]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    try:
        if a[0] == "start":
            print(start())
        elif a[0] == "stop":
            print(stop())
        elif a[0] == "status":
            print(status())
        elif a[0] == "show" and len(a) >= 2:
            print(show(a[1], a[2] if len(a) > 2 else ""))
        elif a[0] == "hook":
            print(hook())
        else:
            print(__doc__)
            sys.exit(2)
    except Exception as e:  # a hook must never break the tool call
        print(f"workspace: {e}")
        if a[0] != "hook":
            sys.exit(1)


if __name__ == "__main__":
    main()
