"""re-env workspace window: one place on the right of the screen where the analysis tools
come up while Claude works, live and interactive.

Windows: a Windows Sandbox window (re-env tools mapped read-only), docked on
the right half of the screen the first time it opens; resize or move it as you like
afterwards. When Claude uses a tool on a file, the file is copied into the sandbox and
the matching GUI tool (Detect It Easy, ImHex, ...) opens with it, maximized and in front
inside the sandbox. Ghidra Live runs on the host (Claude drives it over MCP); it is placed
over the sandbox window, in the same spot, and brought to the front when Claude uses it.

Network (Windows): the sandbox starts without network. It gets network only when a call
asks for it (--network, or show_window(network=True)) and the file it opens is on the
trusted list (files the user owns, added with `trust` by the user). Windows Sandbox cannot
switch network while running, so switching restarts it, and starting with network clears
the files copied in earlier: an untrusted file never meets the network. Network goes off
again by itself: a call with an untrusted file restarts the sandbox without it, and so does
the next call without --network once NET_MINUTES have passed since the last network call.

macOS: there is no Windows Sandbox. The same tools (Detect It Easy, ImHex, Ghidra Live)
open in front through re-focus.sh and are placed on the right half of the screen.

  python workspace.py start [--network]     open the workspace (Windows: the sandbox)
  python workspace.py show TOOL [FILE] [--network] [--select START END]
                                            bring TOOL to the front, with FILE;
                                            imhex: select (and scroll to) bytes START..END
                                            TOOL: die, imhex, x64dbg, x32dbg, procmon, procexp,
                                                  explorer (sandbox), ghidra, log (host)
  python workspace.py hook                  called with a tool call as JSON on stdin (Claude
                                            Code hook or the ARTEX launcher): picks the tool
  python workspace.py stop                  close the sandbox
  python workspace.py net on|off            restart the sandbox with / without network
  python workspace.py trust FILE            put FILE on the trusted list (the user's own
                                            files only; the user decides this, not Claude)
  python workspace.py untrust FILE
  python workspace.py status
  python workspace.py eula accept|decline   you accept (or withdraw) the Sysinternals licence
                                            for Procmon / Process Explorer in the sandbox, so
                                            they open without the licence dialog

The hook follows Claude live: a re-tools hexdump call opens the file in ImHex and selects
the bytes Claude reads (ImHex scrolls there), the other re-tools calls bring Detect It Easy
to the front with the file, Ghidra Live calls bring Ghidra to the front.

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
EULA = WS / "sysinternals-eula-accepted"   # created only by the operator: workspace.py eula accept
TRUSTED = WS / "trusted.json"     # sha256 -> file name: files that may meet the network
NET_MINUTES = int(os.environ.get("RE_ENV_WS_NET_MINUTES", "30") or 30)

# Claude tool -> workspace tool
HOOK_MAP = {
    "detect_it_easy": "die", "file_info": "die", "strings": "die", "floss": "die", "capa": "die",
    "entropy_map": "die", "find_embedded": "die", "yara_scan": "die", "compare_binaries": "die",
    "radare2": "die", "hexdump": "imhex",
}


KZ_MARK = ROOT / "kz-embed"            # written every few seconds while the Kontrollzentrale runs
FOCUS_LOG = ROOT / "logs" / "focus.jsonl"


def embedded() -> bool:
    """True while the Kontrollzentrale is open: it shows the tool windows itself (live capture),
    so the tools open and follow Claude without being pulled in front of the app. The app's own
    "open window" button sets RE_ENV_FORCE_FRONT=1 to really bring one to the front."""
    if os.environ.get("RE_ENV_FORCE_FRONT") == "1":
        return False
    try:
        return time.time() - KZ_MARK.stat().st_mtime < 90
    except OSError:
        return False


def focus_event(tool: str, file: str = "", **extra) -> None:
    """Tells the Kontrollzentrale which tool Claude works in now (its live view follows)."""
    try:
        FOCUS_LOG.parent.mkdir(parents=True, exist_ok=True)
        if FOCUS_LOG.is_file() and FOCUS_LOG.stat().st_size > 1 << 20:
            FOCUS_LOG.write_text("", encoding="utf-8")
        with FOCUS_LOG.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"t": time.time(), "tool": tool, "file": Path(file).name if file else "", **extra}) + "\n")
    except OSError:
        pass


def load_state() -> dict:
    try:
        return json.loads(STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_state(st: dict) -> None:
    WS.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps(st), encoding="utf-8")


def sha256(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_trusted() -> dict:
    try:
        return json.loads(TRUSTED.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def is_trusted(path) -> bool:
    return sha256(path) in load_trusted()


def trust(path: str, on: bool = True) -> str:
    p = Path(path)
    if not p.is_file():
        raise FileNotFoundError(path)
    t = load_trusted()
    digest = sha256(p)
    if on:
        t[digest] = p.name
    else:
        t.pop(digest, None)
    WS.mkdir(parents=True, exist_ok=True)
    TRUSTED.write_text(json.dumps(t, indent=1), encoding="utf-8")
    return f"{p.name} {'is on' if on else 'removed from'} the trusted list ({digest[:12]})"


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

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

    def front(h) -> None:
        """Brings h to the front even from a background process (a hook): Windows only lets
        the foreground thread change the foreground, so attach to it for the call."""
        if not h:
            return
        if user32.IsIconic(h):
            user32.ShowWindow(h, 9)
        fg = user32.GetForegroundWindow()
        me = kernel32.GetCurrentThreadId()
        other = user32.GetWindowThreadProcessId(fg, None) if fg else 0
        attached = bool(other and other != me and user32.AttachThreadInput(me, other, True))
        try:
            user32.keybd_event(0x12, 0, 0, 0)
            user32.keybd_event(0x12, 0, 2, 0)
            user32.BringWindowToTop(h)
            user32.SetForegroundWindow(h)
            if user32.GetForegroundWindow() != h:
                user32.SwitchToThisWindow(h, True)
        finally:
            if attached:
                user32.AttachThreadInput(me, other, False)

    def write_wsb(network: bool = False) -> None:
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
  <Networking>{'Default' if network else 'Disable'}</Networking>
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

    def start(network: bool = False) -> str:
        h = sandbox_window()
        if h:
            return "workspace already open"
        if network:
            shutil.rmtree(TARGETS, ignore_errors=True)   # nothing copied earlier meets the network
        for d in (INBOX, OUTBOX, TARGETS):
            d.mkdir(parents=True, exist_ok=True)
        for f in INBOX.glob("*.json"):
            f.unlink(missing_ok=True)
        (OUTBOX / "status.json").unlink(missing_ok=True)
        shutil.copy2(AGENT, SHARE / "workspace-agent.ps1")
        write_wsb(network)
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
                st["network"] = network
                st["net_until"] = time.time() + NET_MINUTES * 60 if network else 0
                save_state(st)
                break
        else:
            return "the sandbox window did not appear"
        for _ in range(180):
            if agent_status().get("status") == "ready":
                return "workspace open (right half of the screen; " + (
                    f"with network for {NET_MINUTES} min)" if network else "no network)")
            time.sleep(1)
        return "workspace window open; the agent inside has not reported yet"

    def stop() -> str:
        subprocess.run(["taskkill", "/IM", "WindowsSandboxRemoteSession.exe", "/F"], capture_output=True)
        subprocess.run(["taskkill", "/IM", "WindowsSandboxServer.exe", "/F"], capture_output=True)
        subprocess.run(["taskkill", "/IM", "WindowsSandboxClient.exe", "/F"], capture_output=True)
        for _ in range(60):
            if not sandbox_window():
                break
            time.sleep(1)
        st = load_state()
        st.update(network=False, net_until=0)
        save_state(st)
        return "workspace closed"

    def sandbox_network() -> bool:
        return bool(sandbox_window()) and bool(load_state().get("network"))

    def restart(network: bool) -> str:
        stop()
        return start(network)

    def net(on: bool) -> str:
        return restart(on)

    def decide_network(file: str, want: bool):
        """(network the sandbox must have, or None to keep it as it is; refusal message)."""
        trusted = is_trusted(file) if file else True
        if want and not trusted:
            return None, (f"network refused: {Path(file).name} is not on the trusted list. Only the user "
                          f"can allow it, for their own files: python workspace.py trust FILE")
        if want:
            return True, ""
        if not sandbox_network():
            return None, ""
        if not trusted:
            return False, ""          # an untrusted file never meets the network
        if time.time() > load_state().get("net_until", 0):
            return False, ""          # nobody asked for network for a while
        return None, ""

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

    def show(tool: str, file: str = "", auto: bool = False, network: bool = False,
             select: list[int] | None = None) -> str:
        tool = tool.lower()
        if tool in ("ghidra", "log"):
            h = find_window("CodeBrowser", "Ghidra") if tool == "ghidra" else find_window("RE-Protokoll", "re-tools log")
            if not h:
                return f"{tool} window not found"
            focus_event(tool)
            if embedded():
                return f"{tool} is shown live in the Kontrollzentrale"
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
        target, refusal = decide_network(file, network)
        if refusal:
            return refusal
        note = ""
        if not sandbox_window():
            if auto:
                return "workspace is not open (python workspace.py start)"
            msg = start(bool(target))
            if not sandbox_window():
                return msg
        elif target is not None and target != sandbox_network():
            note = (f" (sandbox restarted with network for {NET_MINUTES} min)" if target
                    else " (sandbox restarted without network)")
            restart(target)
            if not sandbox_window():
                return "the sandbox did not come back" + note
        if network and sandbox_network():
            st = load_state()
            st["net_until"] = time.time() + NET_MINUTES * 60
            save_state(st)
        inner = copy_in(file) if file else ""
        agent = SHARE / "workspace-agent.ps1"
        if not agent.is_file() or agent.read_bytes() != AGENT.read_bytes():
            shutil.copy(AGENT, agent)   # new mtime: a running agent hands over to the new one by itself
            time.sleep(3)
        INBOX.mkdir(parents=True, exist_ok=True)
        tmp = INBOX / f"{time.time_ns()}.tmp"
        cmd = {"tool": tool, "file": inner, "eula": EULA.exists()}
        if select and tool == "imhex":
            cmd["select"] = [int(select[0]), int(select[1])]
        tmp.write_text(json.dumps(cmd), encoding="utf-8")
        tmp.rename(tmp.with_suffix(".json"))
        focus_event(tool, file, **({"select": cmd["select"]} if "select" in cmd else {}))
        if not embedded():
            front(sandbox_window())
        return (f"{tool} in front in the workspace" + (f" with {Path(file).name}" if file else "")
                + (f", bytes {select[0]:#x}-{select[1]:#x} selected" if "select" in cmd else "") + note)

    def agent_status() -> dict:
        try:
            return json.loads((OUTBOX / "status.json").read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return {}

    def status() -> str:
        h = sandbox_window()
        st = load_state()
        net_on = bool(h) and bool(st.get("network"))
        return json.dumps({"sandbox_open": bool(h), "network": net_on,
                           "network_until": time.strftime("%H:%M", time.localtime(st.get("net_until", 0)))
                           if net_on else None,
                           "trusted_files": len(load_trusted()), "agent": agent_status() if h else {}})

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

    def start(network: bool = False) -> str:
        return "on macOS the tools open on the right half of the screen; nothing to start"

    def net(on: bool) -> str:
        return "macOS has no sandbox: the tools run on the Mac itself"

    def stop() -> str:
        return "nothing to stop on macOS"

    def _imhex_bin() -> str:
        for a in (ROOT / "apps" / "ImHex.app", Path("/Applications/ImHex.app"), Path.home() / "Applications" / "ImHex.app"):
            b = a / "Contents" / "MacOS" / "imhex"
            if b.is_file():
                return str(b)
        return ""

    def show(tool: str, file: str = "", auto: bool = False, network: bool = False,
             select: list[int] | None = None) -> str:
        tool = tool.lower()
        if tool not in ("die", "imhex", "ghidra", "log"):
            return f"{tool}: not available as a workspace tool on macOS"
        # a hexdump the agent reads opens ImHex even when it is not running yet
        mode = "--start" if (not auto or (tool == "imhex" and select)) else "--auto"
        args = ["bash", str(FOCUS), mode, tool] + ([file] if file else [])
        focus_event(tool, file, **({"select": select} if select else {}))
        r = subprocess.run(args, capture_output=True, text=True, timeout=90, input="{}" if mode == "--auto" else None)
        time.sleep(1)
        out = (r.stdout or r.stderr or "done").strip()
        if tool == "imhex" and select and _imhex_bin():
            time.sleep(2)   # a fresh ImHex needs a moment before it takes forwarded commands
            # a second imhex hands --select to the running instance, which scrolls there
            subprocess.run([_imhex_bin(), "--select", str(int(select[0])), str(int(select[1]))],
                           capture_output=True, timeout=30)
            out += f", bytes {select[0]:#x}-{select[1]:#x} selected"
        if tool != "log" and not embedded():
            _right_half_front()
        return out

    def status() -> str:
        return json.dumps({"platform": "macOS", "focus_off": (ROOT / "focus-off").exists()})


# --------------------------------------------------------------------------- tool container
# While the re-env tool container runs (re_gui.py), Ghidra Live, ImHex and Detect It Easy live
# there and the Kontrollzentrale shows its screen: the hooks open files and switch tools in
# the container instead of on the desktop. Windows-only tools (x64dbg, Procmon, the sandbox)
# stay where they are.
GUI_TOOLS = {"ghidra", "imhex", "die"}
_platform_show = show


def _gui_running() -> bool:
    try:
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        import re_gui
        return re_gui.running()
    except Exception:  # noqa: BLE001
        return False


def show(tool: str, file: str = "", auto: bool = False, network: bool = False,  # noqa: F811
         select: list[int] | None = None) -> str:
    if tool.lower() in GUI_TOOLS and _gui_running():
        import re_gui
        focus_event(tool.lower(), file, **({"select": select} if select else {}))
        return re_gui.show(tool.lower(), file, select=select, auto=auto)
    return _platform_show(tool, file, auto=auto, network=network, select=select)


# --------------------------------------------------------------------------- hook
def select_for_call(name: str, inp: dict) -> list[int] | None:
    """[first, last] byte a re-tools hexdump call reads, for ImHex to select, or None."""
    if not name.endswith("__hexdump") or not isinstance(inp, dict):
        return None
    try:
        off = int(inp.get("offset") or 0)
        n = max(1, min(int(inp.get("length") or 256), 4096))
    except (TypeError, ValueError):
        return None
    return [max(0, off), max(0, off) + n - 1]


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
    name, inp = ev.get("tool_name") or ev.get("name") or "", ev.get("tool_input") or ev.get("input") or {}
    pick = tool_for_call(name, inp)
    if not pick:
        return "nothing to show"
    sel = select_for_call(name, inp) if pick[0] == "imhex" else None
    key = list(pick) + (sel or [])
    st = load_state()
    if st.get("last") == key and time.time() - st.get("last_t", 0) < 20:
        return "already in front"
    st.update(last=key, last_t=time.time())
    save_state(st)
    return show(pick[0], pick[1], auto=True, select=sel)


def main() -> None:
    a = sys.argv[1:]
    network = "--network" in a
    a = [x for x in a if x != "--network"]
    select = None
    if "--select" in a:
        i = a.index("--select")
        select = [int(a[i + 1], 0), int(a[i + 2], 0)]
        del a[i:i + 3]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    try:
        if a[0] == "start":
            print(start(network))
        elif a[0] == "stop":
            print(stop())
        elif a[0] == "status":
            print(status())
        elif a[0] == "show" and len(a) >= 2:
            print(show(a[1], a[2] if len(a) > 2 else "", network=network, select=select))
        elif a[0] == "net" and len(a) == 2 and a[1] in ("on", "off"):
            print(net(a[1] == "on"))
        elif a[0] == "eula" and len(a) == 2 and a[1] in ("accept", "decline"):
            if a[1] == "accept":
                EULA.parent.mkdir(parents=True, exist_ok=True)
                EULA.write_text(time.strftime("%Y-%m-%d %H:%M:%S accepted by the operator\n"), encoding="utf-8")
                print("Sysinternals licence accepted: Procmon and Process Explorer open without its dialog")
            else:
                EULA.unlink(missing_ok=True)
                print("withdrawn: Procmon and Process Explorer show the licence dialog again")
        elif a[0] in ("trust", "untrust") and len(a) == 2:
            print(trust(a[1], a[0] == "trust"))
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
