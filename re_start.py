"""RE Start: one program that gets the whole reverse-engineering suite ready, starts an
analysis in ARTEX (artex-claude) and stays in the middle while it runs.

  python re_start.py                       check and start everything, then show status
  python re_start.py FILE [options]        ... and analyse FILE as an ARTEX task
      --goal TEXT     what to find out (default: full static security assessment)
      --name TEXT     task name (default: "<file> static analysis")
      --own           FILE is your own program: put it on the workspace trusted list
                      (the sandbox may then get network when a step asks for it)
      --no-watch      start the task and exit
  python re_start.py --watch TASK_ID       stay in the middle of a running task

What it makes sure of, in this order (Windows and macOS):
  1. Docker is running (starts Docker Desktop if needed)
  2. ARTEX answers on http://127.0.0.1:8787 (starts its compose stack if needed)
  3. the artex-claude launcher runs (the program that hands ARTEX runs to Claude Code)
  4. re-tools works (MCP self-test: DIE, capa, FLOSS, YARA, radare2, ...)
  5. Ghidra Live is up (starts it from its desktop launcher)
  6. the workspace window is open (Windows Sandbox on the right; Windows only)
  7. the live log window of re-tools is open

While a task runs it is the middleman: every 30 s it checks the tools again and brings
back whatever fell over (Docker, ARTEX, launcher, Ghidra Live), so the next agent run has
every tool again (the launcher tells a run when a tool is still missing), and prints
progress, new findings and the final result. Results travel between the agents through
ARTEX itself (facts, findings, worker traces, the shared Ghidra project). Static analysis only: the file is copied, never run.
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
ARTEX_DIR = ROOT / "artex"
ARTEX_URL = os.environ.get("ARTEX_URL", "http://127.0.0.1:8787").rstrip("/")
TASKS_DIR = ARTEX_DIR / "data" / "tasks"
GHIDRA_URL = "http://127.0.0.1:8765/mcp"
LAUNCHER_LOCK = ROOT / "artex-claude" / "launcher.lock"
DESKTOP = Path.home() / "Desktop"
WIN = os.name == "nt"
MAC = sys.platform == "darwin"
PY = sys.executable
COMPOSE = ["docker-compose.yml", "docker-compose.desktop.yml", "docker-compose.ghidra.yml", "docker-compose.claude.yml"]
DEFAULT_GOAL = (
    "Produce a static security assessment of the binary: toolchain, packing/obfuscation, embedded resources, "
    "network endpoints, how it stores credentials/tokens/secrets, update and signing mechanism, exposed "
    "IPC/command surface, and record every security-relevant weakness as a finding with evidence.")


def say(msg: str) -> None:
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def http_up(url: str, timeout: float = 3) -> bool:
    try:
        urllib.request.urlopen(url, timeout=timeout).close()
        return True
    except urllib.error.HTTPError:
        return True
    except (urllib.error.URLError, OSError, ValueError):
        return False


def wait(check, seconds: int, step: float = 3) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if check():
            return True
        time.sleep(step)
    return check()


def run(cmd, timeout=600, **kw) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout,
                          creationflags=subprocess.CREATE_NO_WINDOW if WIN else 0, **kw)


def open_file(path: Path) -> None:
    """Starts a desktop launcher (.cmd on Windows, .command on macOS) like a double-click."""
    if WIN:
        os.startfile(str(path))
    else:
        subprocess.Popen(["open", str(path)])


# --------------------------------------------------------------------------- checks
def docker_up() -> bool:
    try:
        return run(["docker", "info"], timeout=30).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def ensure_docker() -> str:
    if docker_up():
        return "ok"
    if WIN:
        exe = next((p for p in [Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "DockerDesktop" / "Docker Desktop.exe",
                                Path(os.environ.get("ProgramFiles", r"C:\Program Files")) / "Docker" / "Docker" / "Docker Desktop.exe"]
                    if p.is_file()), None)
        if not exe:
            return "Docker Desktop not found"
        subprocess.Popen([str(exe)])
    elif MAC:
        subprocess.Popen(["open", "-a", "Docker"])
    else:
        return "Docker is not running"
    return "started" if wait(docker_up, 240, 5) else "did not start within 4 min"


def artex_up() -> bool:
    try:
        with urllib.request.urlopen(ARTEX_URL + "/api/health", timeout=5) as r:
            return r.status == 200
    except (urllib.error.URLError, OSError, ValueError):
        return False


def ensure_artex() -> str:
    if artex_up():
        return "ok"
    if not (ARTEX_DIR / "docker-compose.claude.yml").is_file():
        return f"artex-claude is not installed in {ARTEX_DIR} (run artex.ps1 / artex.sh)"
    files = [a for f in COMPOSE if (ARTEX_DIR / f).is_file() for a in ("-f", f)]
    r = run(["docker", "compose", *files, "up", "-d"], cwd=ARTEX_DIR, timeout=600)
    if r.returncode != 0:
        return "compose up failed: " + (r.stderr or r.stdout).strip()[-300:]
    return "started" if wait(artex_up, 180, 5) else "did not answer within 3 min"


def launcher_running() -> bool:
    """The launcher holds a lock on launcher.lock while it runs."""
    if not LAUNCHER_LOCK.exists():
        return False
    try:
        f = open(LAUNCHER_LOCK, "a+")
    except OSError:
        return True
    try:
        if WIN:
            import msvcrt
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        else:
            import fcntl
            fcntl.flock(f.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(f.fileno(), fcntl.LOCK_UN)
        return False
    except OSError:
        return True
    finally:
        f.close()


def ensure_launcher() -> str:
    if launcher_running():
        return "ok"
    if WIN:
        run(["schtasks", "/Run", "/TN", "re-env ARTEX Claude launcher"], timeout=30)
    elif MAC:
        run(["launchctl", "kickstart", f"gui/{os.getuid()}/com.re-env.artex-claude-launcher"], timeout=30)
    if not wait(launcher_running, 20, 2):
        script = ARTEX_DIR / "claude" / "launcher.py"
        if not script.is_file():
            return "launcher not installed (run artex.ps1 / artex.sh)"
        pyw = Path(PY).with_name("pythonw.exe") if WIN else Path(PY)
        subprocess.Popen([str(pyw if pyw.is_file() else PY), str(script)], cwd=script.parent,
                         start_new_session=not WIN,
                         creationflags=(subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS) if WIN else 0)
    return "started" if wait(launcher_running, 30, 2) else "did not start (log: ~/re-env/logs/artex-claude-launcher.log)"


def ensure_retools() -> str:
    check, server = ROOT / "mcp_check.py", ROOT / "re_mcp.py"
    if not server.is_file():
        return f"{server} missing (run the re-env installer)"
    env = dict(os.environ, RE_ENV_HOME=str(ROOT))
    try:
        r = run([PY, "-I", str(check), "120", "--", PY, str(server)], timeout=180, env=env)
    except subprocess.TimeoutExpired:
        return "self-test timed out"
    return "ok" if r.returncode == 0 else "self-test failed: " + (r.stdout + r.stderr).strip()[-300:]


def ensure_ghidra() -> str:
    if http_up(GHIDRA_URL):
        return "ok"
    launcher = DESKTOP / ("Ghidra Live (Claude).cmd" if WIN else "Ghidra Live (Claude).command")
    if not launcher.is_file():
        return f"{launcher} missing (run the re-env installer)"
    open_file(launcher)
    return "started" if wait(lambda: http_up(GHIDRA_URL), 180, 3) else "did not come up within 3 min"


def workspace(*args: str, timeout: int = 400) -> str:
    r = run([PY, str(ROOT / "workspace.py"), *args], timeout=timeout)
    return (r.stdout or r.stderr).strip()


def ensure_workspace() -> str:
    if not WIN:
        return "macOS: tools open on the right half of the screen (no sandbox)"
    if not (ROOT / "workspace.py").is_file():
        return "workspace.py missing (run the re-env installer)"
    try:
        if json.loads(workspace("status", timeout=30)).get("sandbox_open"):
            return "ok"
    except ValueError:
        pass
    return workspace("start")


def ensure_log_window() -> str:
    title = "Claude RE-Protokoll"
    if WIN:
        sys.path.insert(0, str(ROOT))
        try:
            import workspace as ws  # noqa: PLC0415
            if ws.find_window(title):
                return "ok"
        except Exception:  # noqa: BLE001
            pass
    launcher = DESKTOP / (f"{title}.cmd" if WIN else f"{title}.command")
    if not launcher.is_file():
        return "launcher missing (optional)"
    if MAC and (ROOT / ".log-tty").exists():   # written by the open log window
        return "ok"
    open_file(launcher)
    return "started"


CHECKS = [
    ("Docker", ensure_docker, True),
    ("ARTEX", ensure_artex, True),
    ("artex-claude launcher", ensure_launcher, True),
    ("re-tools", ensure_retools, True),
    ("Ghidra Live", ensure_ghidra, False),
    ("workspace window", ensure_workspace, False),
    ("re-tools log window", ensure_log_window, False),
]
# re-checked while a task runs (cheap ones only)
WATCHED = [("Docker", docker_up, ensure_docker), ("ARTEX", artex_up, ensure_artex),
           ("artex-claude launcher", launcher_running, ensure_launcher),
           ("Ghidra Live", lambda: http_up(GHIDRA_URL), ensure_ghidra)]


def preflight() -> bool:
    say("RE Start: checking the suite")
    ok = True
    for name, fn, required in CHECKS:
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001
            res = f"error: {e}"
        good = res in ("ok", "started") or res.startswith(("workspace open", "workspace already", "macOS"))
        say(f"  {'OK ' if good else ('!! ' if required else '-- ')} {name}: {res}")
        ok = ok and (good or not required)
    return ok


# --------------------------------------------------------------------------- ARTEX
def client():
    sys.path.insert(0, str(ARTEX_DIR / "claude"))
    from artex_engine_client import EngineClient  # noqa: PLC0415
    return EngineClient(ARTEX_URL)


def api(c, method: str, path: str, body=None):
    st, text = c.request(method, path, body)
    if st >= 300:
        raise RuntimeError(f"{method} {path}: HTTP {st} {text[:200]}")
    try:
        return json.loads(text)
    except ValueError:
        return text


def create_task(c, file: Path, goal: str, name: str) -> str:
    desc = (f"Static reverse-engineering analysis of {file.name}. In the sandbox it is /workspace/{file.name}; "
            f"on the operator's host the same file is {TASKS_DIR}{os.sep}<task id>{os.sep}{file.name} (the original: {file}), "
            "readable by the host tools re-tools (file_info, detect_it_easy, strings, floss, capa, yara_scan, entropy_map, "
            "find_embedded, hexdump, radare2) and Ghidra Live. Static analysis only: never execute the binary, no debugger, "
            "no network targets, do not contact any host it references.")
    t = api(c, "POST", "/api/tasks", {"name": name, "description": desc, "goal": f"[targetless] {goal}",
                                      "timeout_seconds": 3 * 3600})
    tid = str(t["id"])
    dst = TASKS_DIR / tid
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(file, dst / file.name)
    return tid


def watch(tid: str) -> None:
    c = client()
    say(f"watching task {tid}: {ARTEX_URL} (Ctrl+C stops watching, not the task)")
    last, seen, down = None, set(), set()
    while True:
        for name, up, fix in WATCHED:
            try:
                is_up = up()
            except Exception:  # noqa: BLE001
                is_up = False
            if is_up:
                if name in down:
                    down.discard(name)
                    say(f"{name} is back")
                continue
            if name not in down:
                down.add(name)
                say(f"{name} is down, restarting it")
            try:
                say(f"  {name}: {fix()}")
            except Exception as e:  # noqa: BLE001
                say(f"  {name}: {e}")
        try:
            t = api(c, "GET", f"/api/tasks/{tid}")
            f = t.get("findings") or {}
            state = (t.get("status"), t.get("goals_met"), t.get("goals_total"), json.dumps(f, sort_keys=True))
            if state != last:
                say(f"task {tid}: {t.get('status')}, goals {t.get('goals_met')}/{t.get('goals_total')}, findings {f}")
                last = state
            items = (api(c, "GET", f"/api/exploration/findings?task_id={tid}&page=1&limit=200") or {})
            for it in items.get("items", []) if isinstance(items, dict) else []:
                if it.get("id") not in seen:
                    seen.add(it.get("id"))
                    say(f"  finding [{it.get('severity')}] {it.get('name')}")
            if t.get("status") not in ("running", "pending", "queued", "planning", "paused"):
                say(f"task {tid} ended: {t.get('status')}. Report and findings: {ARTEX_URL}")
                return
        except Exception as e:  # noqa: BLE001
            say(f"ARTEX: {e}")
        time.sleep(30)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("file", nargs="?")
    ap.add_argument("--goal", default=DEFAULT_GOAL)
    ap.add_argument("--name")
    ap.add_argument("--own", action="store_true")
    ap.add_argument("--no-watch", action="store_true")
    ap.add_argument("--watch", metavar="TASK_ID")
    a = ap.parse_args()
    if not preflight():
        say("the suite is not ready (see !! above)")
        return 1
    if a.watch:
        watch(a.watch)
        return 0
    if not a.file:
        say(f"everything is ready. Start an analysis: python re_start.py FILE   (console: {ARTEX_URL})")
        return 0
    f = Path(a.file).expanduser().resolve()
    if not f.is_file():
        say(f"{f} not found")
        return 1
    if a.own and WIN:
        say(workspace("trust", str(f), timeout=60))
    tid = create_task(client(), f, a.goal, a.name or f"{f.name} static analysis")
    say(f"task {tid} started for {f.name}: {ARTEX_URL}")
    if WIN:
        say("workspace: " + workspace("show", "die", str(f), timeout=120))
    if not a.no_watch:
        watch(tid)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        say("stopped watching; the task keeps running in ARTEX")
