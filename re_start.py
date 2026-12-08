"""RE Start: one program that gets the whole reverse-engineering suite ready, starts an
analysis in ARTEX (artex-claude) and stays in the middle while it runs.

  python re_start.py                       check and start everything, then show status
  python re_start.py FILE [options]        ... and analyse FILE as an ARTEX task
      --goal TEXT     what to find out (default: full security assessment)
      --mode static|dynamic|auto
                      static (default): the file is never run. dynamic: it may run, but
                      only isolated (ARTEX's sandbox container, or the offline Windows
                      Sandbox with x64dbg / Procmon / Process Explorer), never on the host.
                      auto: the agents start static and switch on what the goal needs
                      themselves (dynamic run, sandbox network for trusted files, more
                      tools), each step within the same limits, with the reason recorded
      --model M       opus, sonnet, fable, haiku or a model id (default: ARTEX's default
                      profile, i.e. Opus)
      --effort E      low, medium, high, xhigh, max (default: your Claude Code setting)
      --name TEXT     task name (default: "<file> <mode> analysis")
      --own           FILE is your own program: put it on the workspace trusted list
                      (the sandbox may then get network when a step asks for it). With
                      --mode dynamic or auto the agents may also contact the program's
                      own servers (update, release, download hosts) read-only, e.g. to
                      fetch an installer into the task folder: the hosts in --scope at
                      once; the agents find the others in the program. Uncritical ones
                      (named in the program, read-only, port 80/443, no sensitive service)
                      are approved automatically, the rest waits for you in the ARTEX
                      console (Approvals); --no-auto-approve = you approve every host
      --no-watch      start the task and exit
      --no-browser    do not open the task in the ARTEX console (default: RE Start opens
                      it in your browser when the task starts, and with --watch)
  Started without --goal/--mode/--model/--effort in a console (the desktop icon), it asks
  for them; Enter keeps the default.
  python re_start.py --profiles            create the Claude Code model/effort profiles
                                           in ARTEX (also done by every start), so the
                                           ARTEX console offers them per task as well
  python re_start.py URL [options]         analyse a website / web app / API instead
      --web passive|active|auto
                      passive (default): reconnaissance and reading only, no attacks.
                      active: real vulnerability testing, but non-destructive (no DoS, no
                      brute force, no data changes beyond test accounts). auto: starts
                      passive and turns active testing on where the goal needs it
      --scope HOST    more hosts/IPs/CIDRs the agents may touch (repeatable); the URL's
                      host is always in scope, everything else is blocked by ARTEX
      --authorized    confirms you own the target or have written permission to test it
                      (asked when started from the icon; required otherwise)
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
ARTEX itself (facts, findings, worker traces, the shared Ghidra project).

Model and effort are ARTEX LLM profiles ("Claude Code - Opus 5.5 - high", ...): the task
gets the chosen profile, and the artex-claude launcher runs that task's agents with its
model and effort. In the ARTEX console pick the same profiles under the task's LLM
settings; write the mode (static/dynamic) into the task description there.
"""
from __future__ import annotations

import argparse
import ipaddress
import json
import re
import urllib.parse
import os
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

ROOT = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
ARTEX_DIR = ROOT / "artex"
ARTEX_URL = os.environ.get("ARTEX_URL", "http://127.0.0.1:8787").rstrip("/")
TASKS_DIR = ARTEX_DIR / "data" / "tasks"
GHIDRA_URL = "http://127.0.0.1:8765/mcp"
LAUNCHER_LOCK = ROOT / "artex-claude" / "launcher.lock"
AUTO_APPROVE_DIR = ROOT / "artex-claude" / "auto-approve"   # read by the artex-claude launcher
APPROVALS_LOG = ROOT / "artex-claude" / "approvals.jsonl"
DESKTOP = Path.home() / "Desktop"
WIN = os.name == "nt"
MAC = sys.platform == "darwin"
PY = sys.executable
COMPOSE = ["docker-compose.yml", "docker-compose.desktop.yml", "docker-compose.ghidra.yml", "docker-compose.claude.yml"]
DEFAULT_GOAL = (
    "Produce a security assessment of the binary: toolchain, packing/obfuscation, embedded resources, "
    "network endpoints, how it stores credentials/tokens/secrets, update and signing mechanism, exposed "
    "IPC/command surface, and record every security-relevant weakness as a finding with evidence.")
MODELS = {  # choice -> (model id, label)
    "opus": ("claude-opus-5-5", "Opus 5.5"),
    "sonnet": ("claude-sonnet-5-5", "Sonnet 5.5"),
    "fable": ("claude-fable-5-2", "Fable 5.2"),
    "haiku": ("claude-haiku-5-5", "Haiku 5.5"),
}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
# offered in the ARTEX console from the start
STANDARD_PROFILES = [("opus", "medium"), ("opus", "high"), ("opus", "max"), ("sonnet", "medium"),
                     ("sonnet", "high"), ("fable", "high"), ("haiku", "low")]
# Never targets of an ARTEX task from here (not Niklas' own; the Spool project's rule).
BLOCKED_HOSTS = ("instagram.com", "facebook.com", "fbcdn.net", "cdninstagram.com", "meta.com",
                 "graph.facebook.com", "graph.instagram.com", "threads.net", "whatsapp.com")
WEB_GOAL = (
    "Produce a web security assessment of the target: map the application (pages, endpoints, parameters, "
    "authentication and session handling, technologies and versions), check transport security and headers, "
    "and record every security-relevant weakness as a finding with evidence.")
WEB_TEXT = {
    "passive": ("Passive web analysis only: reconnaissance and reading (crawl, fetch pages and assets, inspect "
                "headers, TLS, JavaScript, public endpoints). Send no attack payloads, no fuzzing, no brute force, "
                "no state-changing requests."),
    "active": ("Active web testing is allowed against the scope below, but non-destructive: no denial of service, "
               "no brute force of real accounts, no data deletion or changes beyond test accounts, keep request "
               "rates moderate."),
    "auto": ("Auto mode: start with passive reconnaissance; switch to active testing on your own where the goal "
             "needs it, endpoint by endpoint, and record each switch with its reason as a note or fact. Active "
             "testing stays non-destructive: no denial of service, no brute force of real accounts, no data deletion "
             "or changes beyond test accounts, moderate request rates, and only inside the scope below."),
}
MODE_TEXT = {
    "static": ("Static analysis only: never execute the binary, no debugger, no network targets, do not contact "
               "any host it references."),
    "dynamic": ("Dynamic analysis is allowed, but only isolated: run the binary only inside ARTEX's sandbox container "
                "(if it can run there) or inside the offline Windows workspace sandbox via the re-tools show_window "
                "tools x64dbg, procmon and procexp (the operator watches and interacts there). Never run it on the "
                "operator's host. No network targets; do not contact any host it references."),
    "auto": ("Auto mode: you decide which analysis the goal needs and switch it on yourself, recording each "
             "decision and its reason as a note or fact. Start static (re-tools, Ghidra). Go dynamic only when static "
             "analysis cannot answer a question, and then only isolated: run the binary inside ARTEX's sandbox "
             "container (if it can run there) or inside the offline Windows workspace sandbox via the re-tools "
             "show_window tools x64dbg, procmon and procexp; never on the operator's host. The workspace sandbox "
             "gets network only through show_window(network=True), which works only for files the operator put "
             "on their trusted list; never contact other hosts the binary references, and no network targets."),
}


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


def profile_name(model: str, effort: str) -> str:
    label = MODELS[model][1] if model in MODELS else model
    return f"Claude Code - {label} - {effort or 'default effort'}"


def ensure_profile(c, model: str, effort: str, profiles: list | None = None) -> str:
    """ARTEX LLM profile for this model/effort (created when missing); returns its id.
    Under artex-claude no profile ever calls an API: the launcher reads model and effort."""
    model_id = MODELS[model][0] if model in MODELS else model
    name = profile_name(model, effort)
    if profiles is None:
        profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    for p in profiles:
        if p.get("name") == name or (p.get("model") == model_id and (p.get("reasoning_effort") or "") == effort
                                     and str(p.get("name", "")).startswith("Claude Code")):
            return str(p["id"])
    r = api(c, "POST", "/api/llm/profiles", {"name": name, "format": "anthropic", "model": model_id,
                                             "reasoning_effort": effort, "streaming": True})
    return str(r["id"])


def ensure_standard_profiles(c) -> str:
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    before = len(profiles)
    for m, e in STANDARD_PROFILES:
        ensure_profile(c, m, e, profiles)
    after = len((api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or [])
    return "ok" if after == before else f"created {after - before}"


def ask(prompt: str, choices: list[str] | None = None, default: str = "") -> str:
    hint = f" [{'/'.join(choices)}]" if choices else ""
    while True:
        try:
            v = input(f"{prompt}{hint} (Enter = {default or 'default'}): ").strip()
        except EOFError:
            return default
        if not v:
            return default
        if not choices or v.lower() in choices:
            return v.lower() if choices else v
        if choices and v.isdigit() and 1 <= int(v) <= len(choices):
            return choices[int(v) - 1]
        print(f"  choose one of: {', '.join(choices)}")


def scope_kind(value: str) -> str:
    try:
        if "/" in value:
            ipaddress.ip_network(value, strict=False)
            return "cidr"
        ipaddress.ip_address(value)
        return "ip"
    except ValueError:
        return "domain"


FILE_EXTS = {"exe", "dll", "sys", "msi", "apk", "aab", "ipa", "dmg", "app", "pkg", "so", "dylib", "elf", "bin",
             "jar", "zip", "7z", "rar", "py", "pyc", "js", "wasm", "img", "iso", "efi", "ko", "o", "a"}


def as_url(target: str) -> str | None:
    """The target as a URL when it is one (or a bare host name), else None."""
    if re.match(r"^https?://", target, re.I):
        return target
    ext = target.rsplit("/", 1)[0].rsplit(".", 1)[-1].split(":")[0].lower()
    if ext in FILE_EXTS:
        return None
    if not Path(target).exists() and re.match(r"^[A-Za-z0-9.-]+\.[A-Za-z]{2,}(:\d+)?(/.*)?$", target):
        return "https://" + target
    return None


def blocked(host: str) -> bool:
    h = host.lower().rstrip(".")
    return any(h == b or h.endswith("." + b) for b in BLOCKED_HOSTS)


def create_web_task(c, url: str, goal: str, name: str, web: str, scope: list[str], profile_id: str = "") -> str:
    desc = (f"Web security analysis ({web}) of {url}. Scope: {', '.join(scope)}; ARTEX blocks every other host. "
            + WEB_TEXT[web] + " The operator confirmed they own this target or have written permission to test it.")
    body = {"name": name, "description": desc, "goal": goal, "timeout_seconds": 3 * 3600}
    if profile_id:
        body["llm_profile_ids"] = [int(profile_id)]
    t = api(c, "POST", "/api/tasks", body)
    tid = str(t["id"])
    for v in scope:
        api(c, "POST", f"/api/tasks/{tid}/scope", {"kind": scope_kind(v), "value": v, "reason": "set by RE Start"})
    return tid


def web_main(a, url: str) -> int:
    host = urllib.parse.urlsplit(url).hostname or ""
    scope = [host] + [x for x in (a.scope or []) if x and x != host]
    bad = [h for h in scope if blocked(h)]
    if bad:
        say(f"refused: {', '.join(bad)} may not be a target here")
        return 1
    interactive = sys.stdin.isatty() and not any([a.goal, a.web, a.model, a.effort])
    goal, web, model, effort = a.goal, a.web, a.model, a.effort
    authorized = a.authorized
    if sys.stdin.isatty() and not authorized:
        print(f"\nWeb analysis of {url} (scope: {', '.join(scope)})")
        authorized = ask("Do you own this target or have written permission to test it?", ["y", "n"], "n") == "y"
    if not authorized:
        say("not started: only targets you own or may test (confirm with --authorized)")
        return 1
    if interactive:
        goal = ask("What should be found out? (task / goal)", None, "full web security assessment")
        web = ask("Mode (auto = the agents decide what the goal needs)", ["passive", "active", "auto"], "passive")
        more = ask("More hosts in scope (comma separated)", None, "none")
        if more and more != "none":
            extra = [h.strip() for h in more.split(",") if h.strip()]
            if [h for h in extra if blocked(h)]:
                say("refused: a blocked host is in the extra scope")
                return 1
            scope += [h for h in extra if h not in scope]
        model = ask("Model", list(MODELS), "opus")
        effort = ask("Effort", EFFORTS, "Claude Code setting")
        if effort not in EFFORTS:
            effort = ""
    if not goal or goal == "full web security assessment":
        goal = WEB_GOAL
    web = web or "passive"
    c = client()
    profile_id = ensure_profile(c, model or "opus", effort or "") if (model or effort) else ""
    tid = create_web_task(c, url, goal, a.name or f"{host} web {web} analysis", web, scope, profile_id)
    say(f"task {tid} started for {url} ({web}, scope {', '.join(scope)}"
        + (f", {profile_name(model or 'opus', effort or '')}" if profile_id else ", ARTEX default profile")
        + f"): {ARTEX_URL}")
    if not a.no_browser:
        open_console(tid)
    if not a.no_watch:
        watch(tid)
    return 0


AUTO_TEXT = ("Uncritical hosts are approved automatically within seconds: a host name that appears in the "
             "program file itself (or its domain), port 443/80, a plain GET/HEAD or curl/wget download without "
             "body, cookies or credentials, and no social network, sign-in, payment, AI, analytics or paste "
             "service. Anything else waits for the operator; if a request is still held, continue with other "
             "work and try again later.")
MANUAL_TEXT = "The operator approves each new host in the console; continue with other work meanwhile."
OWN_NET_TEXT = (
    " The operator owns this program and allows contact with its own servers (update, release, download "
    "endpoints) for this task, overriding the no-contact rule above for those hosts only: read-only requests "
    "(GET/HEAD), for example to find and download the newest installer, saved under /workspace/downloads "
    "(that is the operator's computer: {tasks}). Hosts already in scope: {scope}. You do not need to know the "
    "servers in advance: find them in the program (strings, config, update code), then simply request them "
    "read-only; ARTEX holds every new host for approval. {approve} Record which string or code in the program "
    "names each host. "
    "Never contact third-party services the program talks to (social networks, analytics, ad or AI APIs), and "
    "send no credentials or tokens found in the binary to any host.")


def create_task(c, file: Path, goal: str, name: str, mode: str = "static", profile_id: str = "",
                own_net: bool = False, scope: list[str] | None = None, auto_approve: bool = False) -> str:
    desc = (f"Reverse-engineering analysis ({mode}) of {file.name}. In the sandbox it is /workspace/{file.name}; "
            f"on the operator's host the same file is {TASKS_DIR}{os.sep}<task id>{os.sep}{file.name} (the original: {file}), "
            "readable by the host tools re-tools (file_info, detect_it_easy, strings, floss, capa, yara_scan, entropy_map, "
            "find_embedded, hexdump, radare2) and Ghidra Live. " + MODE_TEXT[mode])
    scope = scope or []
    if own_net:
        desc += OWN_NET_TEXT.format(tasks=f"{TASKS_DIR}{os.sep}<task id>{os.sep}downloads",
                                    scope=", ".join(scope) or "none yet",
                                    approve=AUTO_TEXT if auto_approve else MANUAL_TEXT)
    body = {"name": name, "description": desc, "goal": f"[targetless] {goal}", "timeout_seconds": 3 * 3600}
    if own_net:
        body["target_gate"] = True   # new hosts need the operator's approval in the console
    if profile_id:
        body["llm_profile_ids"] = [int(profile_id)]
    t = api(c, "POST", "/api/tasks", body)
    tid = str(t["id"])
    for v in scope:
        api(c, "POST", f"/api/tasks/{tid}/scope", {"kind": scope_kind(v), "value": v, "reason": "set by RE Start"})
    dst = TASKS_DIR / tid
    dst.mkdir(parents=True, exist_ok=True)
    shutil.copy2(file, dst / file.name)
    if own_net and auto_approve:
        AUTO_APPROVE_DIR.mkdir(parents=True, exist_ok=True)
        (AUTO_APPROVE_DIR / f"{tid}.json").write_text(json.dumps({"program": str(file)}), encoding="utf-8")
    return tid


def approvals(c, tid: str, seen: set) -> None:
    """Prints the task's server approvals: the launcher's automatic decisions and the
    requests that wait for the operator in the ARTEX console."""
    try:
        lines = APPROVALS_LOG.read_text(encoding="utf-8").splitlines() if APPROVALS_LOG.is_file() else []
    except OSError:
        lines = []
    for line in lines:
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if str(e.get("task")) != tid or e.get("pending_id") in seen:
            continue
        seen.add(e.get("pending_id"))
        if e.get("decision") == "allowed":
            say(f"  server approved automatically: {e.get('target')} ({e.get('reason')})")
        else:
            say(f"  !! server waits for YOUR approval in the console (Approvals): {e.get('target')} "
                f"- not automatic because: {e.get('reason')}")
    if (AUTO_APPROVE_DIR / f"{tid}.json").is_file():
        return
    try:
        pend = (api(c, "GET", "/api/intercept/pending") or {}).get("pending") or []
    except Exception:  # noqa: BLE001
        return
    for p in pend:
        if str(p.get("task_id")) == tid and p.get("id") not in seen:
            seen.add(p.get("id"))
            first = ((p.get("reason") or "").splitlines() or [""])[0][:160]
            say(f"  !! waits for YOUR approval in the console (Approvals): "
                f"{p.get('target_key') or p.get('tool_name')} ({first})")


def open_console(tid: str = "") -> None:
    """Opens the ARTEX console in the default browser: the task's page if given."""
    url = f"{ARTEX_URL}/function/tasks/detail?id={tid}" if tid else ARTEX_URL
    try:
        ok = webbrowser.open(url)
    except Exception:  # noqa: BLE001
        ok = False
    say(f"ARTEX console {'opened' if ok else 'could not be opened, open it yourself'}: {url}")


def watch(tid: str) -> None:
    c = client()
    say(f"watching task {tid}: {ARTEX_URL} (Ctrl+C stops watching, not the task)")
    last, seen, down, decided = None, set(), set(), set()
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
            approvals(c, tid, decided)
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
    ap.add_argument("--goal")
    ap.add_argument("--mode", choices=["static", "dynamic", "auto"])
    ap.add_argument("--model", help="opus, sonnet, fable, haiku or a model id")
    ap.add_argument("--effort", choices=EFFORTS)
    ap.add_argument("--profiles", action="store_true", help="create the model/effort profiles in ARTEX")
    ap.add_argument("--web", choices=["passive", "active", "auto"])
    ap.add_argument("--scope", action="append")
    ap.add_argument("--authorized", action="store_true")
    ap.add_argument("--name")
    ap.add_argument("--own", action="store_true")
    ap.add_argument("--auto-approve", dest="auto_approve", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--no-watch", action="store_true")
    ap.add_argument("--no-browser", action="store_true", help="do not open the ARTEX console in the browser")
    ap.add_argument("--watch", metavar="TASK_ID")
    a = ap.parse_args()
    if not preflight():
        say("the suite is not ready (see !! above)")
        return 1
    try:
        say(f"ARTEX model/effort profiles: {ensure_standard_profiles(client())}")
    except Exception as e:  # noqa: BLE001
        say(f"ARTEX model/effort profiles: {e}")
    if a.profiles:
        return 0
    if a.watch:
        if not a.no_browser:
            open_console(a.watch)
        watch(a.watch)
        return 0
    if not a.file and sys.stdin.isatty():
        a.file = ask("\nFile or URL to analyse", None, "none, only check the suite").strip('"')
        if a.file == "none, only check the suite":
            a.file = ""
    if not a.file:
        say(f"everything is ready. Start an analysis: python re_start.py FILE|URL   (console: {ARTEX_URL})")
        return 0
    url = as_url(a.file)
    if url:
        return web_main(a, url)
    f = Path(a.file).expanduser().resolve()
    if not f.is_file():
        say(f"{f} not found")
        return 1
    interactive = sys.stdin.isatty() and not any([a.goal, a.mode, a.model, a.effort])
    goal, mode, model, effort = a.goal, a.mode, a.model, a.effort
    if interactive:
        print(f"\nNew analysis of {f.name}")
        goal = ask("What should be found out? (task / goal)", None, "full security assessment")
        mode = ask("Mode (auto = the agents decide what the goal needs)", ["static", "dynamic", "auto"], "static")
        model = ask("Model", list(MODELS), "opus")
        effort = ask("Effort", EFFORTS, "Claude Code setting")
        if effort not in EFFORTS:
            effort = ""
        if not a.own:
            a.own = ask("Is this your own program (may get network / contact its own servers)?", ["y", "n"], "n") == "y"
        if a.own and mode in ("auto", "dynamic"):
            more = ask("Servers you already know (optional, comma separated; the agents find the "
                       "others in the program themselves)", None, "none")
            if more and more != "none":
                a.scope = (a.scope or []) + [h.strip() for h in more.split(",") if h.strip()]
            if a.auto_approve is None:
                a.auto_approve = ask("Approve uncritical servers automatically? (named in the program, "
                                     "read-only, port 80/443, no sensitive service; the rest asks you)",
                                     ["y", "n"], "y") == "y"
    if not goal or goal == "full security assessment":
        goal = DEFAULT_GOAL
    mode = mode or "static"
    c = client()
    profile_id = ensure_profile(c, model or "opus", effort or "") if (model or effort) else ""
    if a.own and WIN:
        say(workspace("trust", str(f), timeout=60))
    own_net = bool(a.own) and mode in ("auto", "dynamic")
    scope = [h for h in (a.scope or []) if h]
    bad = [h for h in scope if blocked(h)]
    if bad:
        say(f"refused: {', '.join(bad)} may not be contacted here")
        return 1
    if scope and not own_net:
        say("note: --scope for a file only applies with --own and --mode dynamic/auto; ignored")
        scope = []
    auto_approve = own_net and a.auto_approve is not False
    tid = create_task(c, f, goal, a.name or f"{f.name} {mode} analysis", mode, profile_id, own_net, scope,
                      auto_approve)
    if own_net:
        say(f"the agents may contact the program's own servers read-only: {', '.join(scope) or 'none given'}; "
            "they find the others in the program. "
            + ("Uncritical ones are approved automatically, the rest waits for you in the ARTEX console (Approvals)"
               if auto_approve else "Each new host waits for your approval in the ARTEX console (Approvals)"))
    say(f"task {tid} started for {f.name} ({mode}"
        + (f", {profile_name(model or 'opus', effort or '')}" if profile_id else ", ARTEX default profile")
        + f"): {ARTEX_URL}")
    if not a.no_browser:
        open_console(tid)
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
