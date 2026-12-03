"""Start pyghidra-mcp (the headless MCP server "ghidra") on a Ghidra project that no
other process holds.

A Ghidra project can be open in one process at a time. Every Claude Code session
starts its own "ghidra" server, and a server left behind by a session that did not
shut down cleanly keeps its lock, so the next one died with
"LockException: Unable to lock project!" while "ghidra-live" (own project) worked.

This wrapper
  1. stops leftover stdio pyghidra-mcp servers on the same project folder whose
     Claude Code is gone (parent process is launchd/init),
  2. takes the project from --project-name (default my_project) if it is free,
     otherwise my_project-2, my_project-3, ... (a second Claude session gets its own),
  3. replaces itself with pyghidra-mcp from the same venv.

Usage (macOS/Linux):  python ghidra_mcp.py --project-path DIR [pyghidra-mcp options]
"""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

SLOTS = 9          # my_project, my_project-2 ... my_project-9
WAIT_S = 5         # a server that is just shutting down gets this long to let go


def _say(msg: str) -> None:
    print(f"[ghidra_mcp] {msg}", file=sys.stderr, flush=True)


def _opt(args: list[str], name: str, default: str | None = None) -> str | None:
    for i, a in enumerate(args):
        if a == name and i + 1 < len(args):
            return args[i + 1]
        if a.startswith(name + "="):
            return a.split("=", 1)[1]
    return default


def _locked(project_dir: Path, name: str) -> bool:
    """True while a running Ghidra holds the project. Ghidra keeps a FileChannel lock
    on <name>.lock~ (fcntl on macOS/Linux), the same lock fcntl.lockf probes here; a
    stale <name>.lock without a live holder does not count (Ghidra takes it over)."""
    import fcntl

    chan = project_dir / f"{name}.lock~"
    if not (project_dir / f"{name}.lock").exists() or not chan.exists():
        return False
    try:
        fd = os.open(chan, os.O_WRONLY | os.O_APPEND)
    except OSError:
        return False
    try:
        fcntl.lockf(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        fcntl.lockf(fd, fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        os.close(fd)


def _stop_orphans(project_dirs: set[str]) -> None:
    """SIGINT (pyghidra-mcp saves and closes on it) stdio servers for this project
    folder whose parent is gone (macOS: reparented to launchd, pid 1). HTTP/GUI
    servers (live mode) are left alone."""
    try:
        ps = subprocess.run(["ps", "-axo", "pid=,ppid=,command="], capture_output=True,
                            text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return
    victims = []
    for line in ps.splitlines():
        parts = line.split(None, 2)
        if len(parts) < 3:
            continue
        pid, ppid, cmd = int(parts[0]), int(parts[1]), parts[2]
        if (pid != os.getpid() and ppid == 1 and "pyghidra-mcp" in cmd
                and any(d in cmd for d in project_dirs) and "--gui" not in cmd
                and "streamable-http" not in cmd and " sse" not in cmd):
            victims.append(pid)
    for pid in victims:
        _say(f"stopping leftover pyghidra-mcp (pid {pid}) from a closed Claude session")
        try:
            os.kill(pid, signal.SIGINT)
        except OSError:
            pass
    deadline = time.time() + 15
    for pid in victims:
        while time.time() < deadline:
            try:
                os.kill(pid, 0)
            except OSError:
                break
            time.sleep(0.3)
        else:
            try:
                os.kill(pid, signal.SIGTERM)
            except OSError:
                pass


def _pick(project_dir: Path, base: str) -> str:
    """base if free (waiting up to WAIT_S for a server that is shutting down),
    else the first free base-2 ... base-SLOTS."""
    deadline = time.time() + WAIT_S
    while _locked(project_dir, base):
        if time.time() >= deadline:
            for i in range(2, SLOTS + 1):
                if not _locked(project_dir, f"{base}-{i}"):
                    return f"{base}-{i}"
            _say(f"all {SLOTS} projects in {project_dir} are in use; trying {base}")
            break
        time.sleep(0.5)
    return base


def main() -> None:
    args = sys.argv[1:]
    project_dir = Path(_opt(args, "--project-path", "pyghidra_mcp_projects")).expanduser()
    base = _opt(args, "--project-name", "my_project")
    exe = Path(sys.executable).parent / "pyghidra-mcp"
    if not exe.exists():
        exe = Path(sys.executable).parent / "pyghidra-mcp.exe"

    if os.name == "posix" and project_dir.is_dir():
        if sys.platform == "darwin":  # elsewhere pid 1 may be a container's own init
            _stop_orphans({str(project_dir), str(project_dir.resolve())})
        chosen = _pick(project_dir, base)
        if chosen != base:
            _say(f"project {base} is open in another Claude session (or another Ghidra); "
                 f"using {chosen}. Leftovers: pgrep -fl pyghidra-mcp")
            args = [a for i, a in enumerate(args)
                    if a != "--project-name" and not a.startswith("--project-name=")
                    and (i == 0 or args[i - 1] != "--project-name")]
            args += ["--project-name", chosen]

    os.execv(str(exe), [str(exe), *args])


if __name__ == "__main__":
    main()
