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
      --model M       opus, sonnet, mythos, haiku or a model id (default: ARTEX's default
                      profile, i.e. Opus). In API mode with an AI/ML API key also deepseek
                      (DeepSeek V4.1 Flash 1214), deepseek-uncensored, qwen4-max, qwen4,
                      qwen4-uncensored (only those the key may use)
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
      --complete ID   mark task ID done by hand (e.g. a paused one); every result stays
      --no-history    do not reuse earlier runs. By default a new task builds on the
                      earlier ARTEX tasks of the same file (same SHA-256) or of another
                      version of the same program (same file name without version
                      numbers): their facts and findings are inherited read-only
                      (ARTEX source tasks), their notes, scripts and patches are copied to
                      /workspace/previous/<task id>/, and Ghidra Live's earlier import
                      (with its renames and comments) is reused
      --with FILE     more files that belong to FILE (DLLs, configs, data; repeatable),
                      copied next to it into the task folder and named in the task
      --no-preflight  skip the suite check (the Kontrollzentrale runs it itself)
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
  python re_start.py --api-setup [--new-api-key]
                                           API mode (artex.sh --engine api / artex.ps1
                                           -Engine api runs it): asks once for the
                                           Anthropic API key (hidden input), checks it,
                                           stores it in ~/re-env/artex-claude/anthropic-api-key
                                           (readable by you only), puts it on the
                                           "Anthropic API - <model> - <effort>" profiles
                                           and makes "Anthropic API - Opus 5.6 - high" active
  python re_start.py --api-setup --provider aimlapi [--new-api-key]
                                           the same for AI/ML API (artex.sh --aimlapi /
                                           artex.ps1 -AimlApi): key in ~/re-env/artex-claude/
                                           aimlapi-api-key, "AI/ML API - DeepSeek V4.1 Flash
                                           1214 - <effort>" profiles (OpenAI-compatible,
                                           https://api.aimlapi.com/v1, only for the models
                                           the key may use); with --provider that provider's
                                           main profile becomes the active one, and ARTEX's
                                           failover is set to that provider only: the selected
                                           model is retried, then the provider's backup model
                                           (AI/ML API: Qwen4); no other provider's profile
  python re_start.py --claude-setup        Claude Code engine (artex.sh / artex.ps1 run it):
                                           a Claude profile is the active one again

What it makes sure of, in this order (Windows and macOS):
  1. Docker is running (starts Docker Desktop if needed)
  2. ARTEX answers on http://127.0.0.1:8787 (starts its compose stack if needed)
  3. the artex-claude launcher runs (the program that hands ARTEX runs to Claude Code)
  4. re-tools works (MCP self-test: DIE, capa, FLOSS, YARA, radare2, ...)
  5. Ghidra Live is up (the tool container's when its image exists, else the desktop launcher)
  6. the workspace window is open (Windows Sandbox on the right; Windows only)
  7. the live log window of re-tools is open

While a task runs it is the middleman: every 30 s it checks the tools again and brings
back whatever fell over (Docker, ARTEX, launcher, Ghidra Live), so the next agent run has
every tool again (the launcher tells a run when a tool is still missing), and prints
progress, new findings and the final result. Results travel between the agents through
ARTEX itself (facts, findings, worker traces, the shared Ghidra project).

Model and effort are ARTEX LLM profiles ("Claude Code - Opus 5.6 - high", ...): the task
gets the chosen profile, and the artex-claude launcher runs that task's agents with its
model and effort. In the ARTEX console pick the same profiles under the task's LLM
settings; write the mode (static/dynamic) into the task description there.

API mode (engine "api" in ~/re-env/artex-claude/engine, set by artex.sh --engine api /
artex.ps1 -Engine api): ARTEX runs "normally", its own agents call the Anthropic API with
the key of the "Anthropic API - ..." profiles; there is no launcher, and the agents have
only ARTEX's own tools (sandbox, Ghidra sidecar), not re-tools or Ghidra Live on the host.
RE Start then skips the launcher check and gives tasks the "Anthropic API" profiles, or
"AI/ML API" ones for --model deepseek when an AI/ML API key is stored (only models whose
provider has a key are offered). DeepSeek never runs under the Claude Code engine.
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
ENGINE_FILE = ROOT / "artex-claude" / "engine"            # claude | api | upstream (artex.sh / artex.ps1)
API_KEY_FILE = ROOT / "artex-claude" / "anthropic-api-key"  # API mode only, readable by the user only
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
    "opus": ("claude-opus-5-6", "Opus 5.6"),
    "sonnet": ("claude-sonnet-5-5", "Sonnet 5.5"),
    "mythos": ("claude-mythos-5-2", "Mythos 5.2"),  # Niklas' choice instead of Fable (2026-12-09)
    "haiku": ("claude-haiku-5-5", "Haiku 5.5"),
    # API mode only, through AI/ML API (Niklas' choice 2026-12-15): DeepSeek V4.1 Flash, the
    # 2026-12-14 build. ARTEX calls it OpenAI-compatible; it echoes DeepSeek's reasoning_content.
    "deepseek": ("deepseek/deepseek-v4.1-flash-1214", "DeepSeek V4.1 Flash 1214"),
    # More AI/ML API models (Niklas' choice 2026-12-15, his key allows only some of them; RE Start
    # offers the ones the key may use, found out at setup). "Uncensored" = AI/ML API's builds
    # without refusal behavior; ARTEX's scope rules and approvals still apply.
    "deepseek-uncensored": ("aimlapi/deepseek-v4.1-flash-1214-uncensored", "DeepSeek V4.1 Flash 1214 Uncensored"),
    "qwen4-max": ("alibaba/qwen4-max", "Qwen4 Max"),
    "qwen4": ("alibaba/qwen4-35b-a3b", "Qwen4 35B A3B"),
    "qwen4-uncensored": ("aimlapi/qwen4-35b-a3b-uncensored", "Qwen4 35B A3B Uncensored"),
}
EFFORTS = ["low", "medium", "high", "xhigh", "max"]
# API providers of ARTEX's own agents (engine "api"). A model not in MODEL_PROVIDER is Anthropic's.
PROVIDERS = {
    "anthropic": {"label": "Anthropic API", "main": "opus", "key_file": API_KEY_FILE, "format": "anthropic",
                  "base_url": "", "flag_sh": "--api", "flag_ps": "-Api",
                  "new_sh": "--api --new-api-key", "new_ps": "-Api -NewApiKey",
                  "where": "console.anthropic.com -> API Keys; starts with sk-ant-"},
    "aimlapi": {"label": "AI/ML API", "main": "deepseek", "key_file": ROOT / "artex-claude" / "aimlapi-api-key",
                "format": "openai", "base_url": "https://api.aimlapi.com/v1", "flag_sh": "--aimlapi",
                "flag_ps": "-AimlApi", "new_sh": "--aimlapi --new-api-key", "new_ps": "-AimlApi -NewApiKey",
                "where": "https://aimlapi.com/app/keys",
                # backup model when the selected one keeps failing (Niklas' choice 2026-12-15:
                # Qwen for now): the first of these the key may use
                "backup": ("qwen4-max", "qwen4", "qwen4-uncensored")},
}
MODEL_PROVIDER = {m: "aimlapi" for m in ("deepseek", "deepseek-uncensored", "qwen4-max", "qwen4", "qwen4-uncensored")}
# The AI/ML API models this key may use (re_start.py --api-setup --provider aimlapi finds out)
AIMLAPI_MODELS_FILE = ROOT / "artex-claude" / "aimlapi-models.json"
# Profile settings per model beyond model/effort: context window (K tokens) and AI/ML API's list
# prices in USD per 1M tokens (aimlapi.com/models, checked 2026-12-15), so ARTEX's budget counts.
# (contextLength from AI/ML API's model list; prices only where AI/ML API publishes them).
MODEL_EXTRA = {"deepseek": {"context_window_k": 1024, "price_input_per_m": 0.3174,
                            "price_output_per_m": 1.2696, "price_cache_read_per_m": 0.006348},
               "deepseek-uncensored": {"context_window_k": 976},
               "qwen4-max": {"context_window_k": 976},
               "qwen4": {"context_window_k": 976},
               "qwen4-uncensored": {"context_window_k": 256}}
# reasoning_effort values per model (AI/ML API docs): DeepSeek low/medium/high/max, Qwen4 Max and
# Qwen4 35B Uncensored low/high/xhigh, Qwen4 35B low/medium/high.
EFFORT_MAP = {"deepseek": {"xhigh": "max"}, "deepseek-uncensored": {"xhigh": "max"},
              "qwen4-max": {"medium": "high", "max": "xhigh"},
              "qwen4-uncensored": {"medium": "high", "max": "xhigh"},
              "qwen4": {"xhigh": "high", "max": "high"}}
# offered in the ARTEX console from the start (API mode: per provider whose key is stored)
STANDARD_PROFILES = [("opus", "medium"), ("opus", "high"), ("opus", "max"), ("sonnet", "medium"),
                     ("sonnet", "high"), ("mythos", "high"), ("haiku", "low"),
                     ("deepseek", "medium"), ("deepseek", "high"), ("deepseek", "max"),
                     ("deepseek-uncensored", "medium"), ("deepseek-uncensored", "high"),
                     ("deepseek-uncensored", "max"), ("qwen4-max", "high"), ("qwen4-max", "max"),
                     ("qwen4", "medium"), ("qwen4", "high"), ("qwen4-uncensored", "high"),
                     ("qwen4-uncensored", "max")]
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
    env = dict(os.environ, ARTEX_ENGINE="api" if engine() == "api" else "claude-code")
    r = run(["docker", "compose", *files, "up", "-d"], cwd=ARTEX_DIR, timeout=600, env=env)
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


def engine() -> str:
    """ARTEX engine chosen with artex.sh / artex.ps1: claude (Claude Code launcher, default),
    api (ARTEX's own agents on the Anthropic API) or upstream (original ARTEX release)."""
    try:
        e = ENGINE_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        e = ""
    return e if e in ("claude", "api", "upstream") else "claude"


def api_mode() -> bool:
    """ARTEX's own agents call an LLM API (engine api or upstream): no launcher."""
    return engine() in ("api", "upstream")


def ensure_launcher() -> str:
    if api_mode():
        return "not needed (ARTEX runs per API)"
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


def _gui_container():
    """re_gui.py when the tool container is set up here (its image exists), else None."""
    for d in (Path(__file__).resolve().parent, ROOT):
        if (d / "re_gui.py").is_file() and str(d) not in sys.path:
            sys.path.insert(0, str(d))
    try:
        import re_gui  # noqa: PLC0415
        return re_gui if docker_up() and re_gui.image_hash() else None
    except Exception:  # noqa: BLE001
        return None


def ensure_ghidra() -> str:
    if http_up(GHIDRA_URL):
        return "ok"
    # Ghidra Live from the tool container when it is set up: the host's Ghidra Live would
    # take its port (8765) and the container could not start any more
    g = _gui_container()
    note = ""
    if g:
        try:
            g.start(log=say)
            if wait(lambda: http_up(GHIDRA_URL), 180, 3):
                return "started (tool container)"
            note = "tool container: Ghidra Live did not come up within 3 min; "
        except Exception as e:  # noqa: BLE001
            note = f"tool container: {e}; "
        if http_up(GHIDRA_URL):
            return note + "ok"
    launcher = DESKTOP / ("Ghidra Live (Claude).cmd" if WIN else "Ghidra Live (Claude).command")
    if not launcher.is_file():
        return f"{launcher} missing (run the re-env installer)"
    open_file(launcher)
    return note + ("started" if wait(lambda: http_up(GHIDRA_URL), 180, 3) else "did not come up within 3 min")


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
    if os.environ.get("RE_ENV_KZ"):
        return "in der Kontrollzentrale"   # the app shows the log itself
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
           ("artex-claude launcher", lambda: api_mode() or launcher_running(), ensure_launcher),
           ("Ghidra Live", lambda: http_up(GHIDRA_URL), ensure_ghidra)]


def preflight() -> bool:
    say("RE Start: checking the suite")
    ok = True
    for name, fn, required in CHECKS:
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001
            res = f"error: {e}"
        good = res in ("ok", "started") or res.startswith(("workspace open", "workspace already", "macOS", "in der",
                                                           "not needed"))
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


def provider_of(model: str) -> str:
    """API provider of a model choice (or model id): "anthropic" unless MODEL_PROVIDER says otherwise."""
    for k, (mid, _label) in MODELS.items():
        if model == mid:
            model = k
    return MODEL_PROVIDER.get(model, "anthropic")


def model_effort(model: str, effort: str) -> str:
    """The effort the model's API understands (DeepSeek has no xhigh)."""
    return EFFORT_MAP.get(model, {}).get(effort, effort)


def profile_prefix(model: str = "opus") -> str:
    return PROVIDERS[provider_of(model)]["label"] if api_mode() else "Claude Code"


def profile_name(model: str, effort: str) -> str:
    label = MODELS[model][1] if model in MODELS else model
    return f"{profile_prefix(model)} - {label} - {model_effort(model, effort) or 'default effort'}"


def read_api_key(provider: str = "anthropic") -> str:
    try:
        return Path(PROVIDERS[provider]["key_file"]).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def available_models() -> dict:
    """The model choices that can run now: Claude Code runs only Claude models; API mode runs
    the models of every provider whose key is stored (all, before any key is stored)."""
    if not api_mode():
        return {k: v for k, v in MODELS.items() if provider_of(k) == "anthropic"}
    keyed = {p for p in PROVIDERS if read_api_key(p)}
    allowed = aimlapi_allowed()
    return {k: v for k, v in MODELS.items() if not keyed or (
        provider_of(k) in keyed and (provider_of(k) != "aimlapi" or allowed is None or k in allowed))}


def aimlapi_allowed() -> list | None:
    """The AI/ML API model choices the stored key may use, None when not known yet."""
    try:
        v = json.loads(AIMLAPI_MODELS_FILE.read_text(encoding="utf-8"))
        return [m for m in v if m in MODELS] if isinstance(v, list) else None
    except (OSError, ValueError):
        return None


def default_model() -> str:
    models = available_models()
    return "opus" if "opus" in models else next(iter(models), "opus")


def profile_body(model: str, effort: str, key: str = "") -> dict:
    """ARTEX LLM profile for model/effort; with key it calls the model's API provider."""
    prov = PROVIDERS[provider_of(model)]
    body = {"name": profile_name(model, effort), "format": prov["format"],
            "model": MODELS[model][0] if model in MODELS else model,
            "reasoning_effort": model_effort(model, effort), "streaming": True,
            # never a failover target by itself: set_failover picks the chain (one provider only)
            "pool_exclude": True}
    if prov["base_url"]:
        body["base_url"] = prov["base_url"]
    body.update(MODEL_EXTRA.get(model, {}))
    if key:
        body["api_key"] = key
    return body


def ensure_profile(c, model: str, effort: str, profiles: list | None = None) -> str:
    """ARTEX LLM profile for this model/effort (created when missing); returns its id.
    Under artex-claude no profile ever calls an API: the launcher reads model and effort.
    In API mode the profiles are "<provider> - ..." ("Anthropic API", "AI/ML API") and carry
    that provider's stored API key."""
    prov = provider_of(model)
    if not api_mode() and prov != "anthropic":
        raise RuntimeError(f"{MODELS.get(model, (model, model))[1]} runs only with ARTEX per API: bash artex.sh "
                           f"{PROVIDERS[prov]['flag_sh']} / artex.ps1 {PROVIDERS[prov]['flag_ps']}")
    body = profile_body(model, effort)
    model_id, effort = body["model"], body["reasoning_effort"]
    if profiles is None:
        profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    for p in profiles:
        if p.get("name") == body["name"] or (p.get("model") == model_id and (p.get("reasoning_effort") or "") == effort
                                             and str(p.get("name", "")).startswith(profile_prefix(model))):
            return str(p["id"])
    if api_mode():
        key = read_api_key(prov)
        if not key:
            raise RuntimeError(f"no {PROVIDERS[prov]['label']} key stored: run bash artex.sh "
                               f"{PROVIDERS[prov]['flag_sh']} / artex.ps1 {PROVIDERS[prov]['flag_ps']}")
        body["api_key"] = key
    r = api(c, "POST", "/api/llm/profiles", body)
    return str(r["id"])


def clean_api_key(raw: str) -> str:
    """The key as pasted, without what terminals add around it: bracketed-paste markers
    (ESC[200~ ... ESC[201~, also without the ESC), other control characters, spaces, line
    breaks, quotes and a leading "Bearer "."""
    k = raw
    for m in ("\x1b[200~", "\x1b[201~", "[200~", "[201~", "^[[200~", "^[[201~"):
        k = k.replace(m, "")
    k = "".join(ch for ch in k if ch.isprintable() and not ch.isspace())
    k = k.strip("'\"`")
    if k.lower().startswith("bearer"):
        k = k[6:]
    return k


def api_error(e: urllib.error.HTTPError) -> str:
    """The provider's own error message from an HTTP error response (never contains the key)."""
    try:
        body = e.read().decode("utf-8", "replace")
    except OSError:
        return ""
    try:
        j = json.loads(body)
    except ValueError:
        return body.strip()[:300]
    err = j.get("error") if isinstance(j, dict) else None
    msg = (err.get("message") if isinstance(err, dict) else err) or (j.get("message") if isinstance(j, dict) else "")
    return str(msg or body)[:300]


PROBE_TIMEOUT = 20  # s per model; AI/ML API refuses a model the key may not use in under a second


def probe_aimlapi(key: str, log=None) -> tuple[list, str]:
    """Which AI/ML API models of MODELS this key may use: a tiny chat completion per model, all at
    once (a fraction of a cent each; a model the key may not use answers 403 at once and costs
    nothing). A model that does not answer within PROBE_TIMEOUT got past the key check (refusals
    come back at once) and counts as allowed, but slow (Qwen4 35B Uncensored takes ~50 s).
    Returns (allowed choices, "") or ([], the problem: 'invalid: ...' / 'not reachable ...')."""
    from concurrent.futures import ThreadPoolExecutor  # noqa: PLC0415
    log = log or (lambda _m: None)
    models = [m for m in MODELS if provider_of(m) == "aimlapi"]
    with ThreadPoolExecutor(len(models)) as ex:
        results = list(ex.map(lambda m: check_api_key(key, "aimlapi", MODELS[m][0], PROBE_TIMEOUT), models))
    allowed, refused, down = [], "", ""
    for m, res in zip(models, results):
        if "HTTP 401" in res:
            return [], res
        if res.startswith("timeout"):
            allowed.append(m)
            log(f"  {MODELS[m][1]}: allowed (slow: no answer within {PROBE_TIMEOUT} s)")
        elif res.startswith("not reachable"):
            down = res
            log(f"  {MODELS[m][1]}: {res}")
        elif res.startswith("invalid"):
            refused = res
            log(f"  {MODELS[m][1]}: not allowed for this key")
        else:                       # ok, or another answer (400 ...): the key got through
            allowed.append(m)
            log(f"  {MODELS[m][1]}: allowed")
    return allowed, ("" if allowed else (down or refused or "invalid: no model allowed"))


def check_api_key(key: str, provider: str = "anthropic", model: str = "", timeout: float = 30) -> str:
    """'ok', 'invalid: <provider's message>' or another problem. Anthropic: a model list call.
    AI/ML API: a one-token chat completion with model (default DeepSeek Flash; a fraction of a
    cent), as its model list needs no key."""
    if provider == "aimlapi":
        # reasoning off and a few tokens: with thinking on, one token can take a minute
        data = json.dumps({"model": model or MODELS["deepseek"][0], "max_tokens": 8, "reasoning_effort": "none",
                           "messages": [{"role": "user", "content": "Say OK"}]}).encode()
        req = urllib.request.Request(PROVIDERS["aimlapi"]["base_url"] + "/chat/completions", data=data,
                                     headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    else:
        req = urllib.request.Request("https://api.anthropic.com/v1/models?limit=1",
                                     headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return "ok" if r.status == 200 else f"HTTP {r.status}"
    except urllib.error.HTTPError as e:
        msg = api_error(e)
        if e.code in (401, 403):
            return f"invalid: HTTP {e.code}" + (f": {msg}" if msg else "")
        return f"HTTP {e.code}" + (f": {msg}" if msg else "")
    except TimeoutError:
        return f"timeout (no answer within {timeout:g} s)"
    except (urllib.error.URLError, OSError) as e:
        if isinstance(getattr(e, "reason", None), TimeoutError):
            return f"timeout (no answer within {timeout:g} s)"
        return f"not reachable ({e})"


def store_allowed(models: list) -> None:
    AIMLAPI_MODELS_FILE.parent.mkdir(parents=True, exist_ok=True)
    AIMLAPI_MODELS_FILE.write_text(json.dumps(models) + "\n", encoding="utf-8")


def store_api_key(key: str, provider: str = "anthropic") -> None:
    path = Path(PROVIDERS[provider]["key_file"])
    path.parent.mkdir(parents=True, exist_ok=True)
    if WIN:
        path.write_text(key + "\n", encoding="utf-8")
        # Readable by the current user only (like .claude-mcp).
        run(["icacls", str(path), "/inheritance:r", "/grant:r",
             f"{os.environ.get('USERNAME', '')}:(R,W)"], timeout=30)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(key + "\n")
        os.chmod(path, 0o600)


def api_setup(new_key: bool = False, provider: str = "anthropic", activate: bool = False) -> int:
    """API mode: the provider's API key (asked once, hidden), its "<provider> - <model> - <effort>"
    profiles with it, and one small test request from ARTEX. Anthropic: "Anthropic API - Opus 5.6 -
    high"; AI/ML API: "AI/ML API - DeepSeek V4.1 Flash 1214 - high". That profile becomes active
    when no API profile is active yet. The key goes only to ARTEX and to that provider."""
    import getpass  # noqa: PLC0415
    prov = PROVIDERS[provider]
    label, key_file = prov["label"], prov["key_file"]
    if engine() != "api":
        say(f"--api-setup is for API mode: run bash artex.sh {prov['flag_sh']} / artex.ps1 {prov['flag_ps']}")
        return 1
    key = "" if new_key else read_api_key(provider)
    if not key:
        if not sys.stdin.isatty():
            say(f"no {label} key in {key_file}: start this once in a terminal to enter it")
            return 1
        print(f"{label} key for ARTEX ({prov['where']}).")
        print("Hidden input (nothing shows while you paste or type), then Enter.")
        print("Stored only on this computer and in ARTEX.")
        for _ in range(3):
            raw = getpass.getpass("API key: ")
            key = clean_api_key(raw)
            if not key:
                say("empty input; paste the key and press Enter")
                continue
            note = f"{len(key)} characters" + (f", cleaned from {len(raw.strip())} pasted" if len(raw.strip()) != len(key) else "")
            say(f"checking the key ({note}) ...")
            if provider == "aimlapi":
                allowed, res = probe_aimlapi(key, say)
                res = res or "ok"
                if allowed:
                    store_allowed(allowed)
            else:
                res = check_api_key(key, provider)
            if res == "ok":
                break
            if res.startswith("invalid"):
                say(f"{label} refused this key: {res[len('invalid: '):]}")
                say("check that you copied the whole key from " + prov["where"] + " (401 = wrong or "
                    "deleted key; 403 = key without access, e.g. no credit yet or the model is not "
                    "allowed for the key: allow it there under the key's models); try again")
                key = ""
                continue
            say(f"could not check the key ({res}); storing it anyway")
            break
        if not key:
            say("no valid key entered; ARTEX keeps running, but its agents cannot work yet")
            return 1
        store_api_key(key, provider)
        say(f"API key stored in {key_file} (readable by you only)")
    allowed = None
    if provider == "aimlapi":
        allowed = aimlapi_allowed()
        if allowed is None:
            say(f"checking which {label} models this key may use ...")
            allowed, res = probe_aimlapi(key, say)
            if not allowed:
                say(f"{label}: no model usable with this key ({res}); allow one at {prov['where']}")
                return 1
            store_allowed(allowed)
        say(f"{label} models this key may use: {', '.join(MODELS[m][1] for m in allowed)}")
    c = client()
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    mine = [(m, e) for m, e in STANDARD_PROFILES if provider_of(m) == provider
            and (allowed is None or m in allowed)]
    made, seen = 0, set()
    for m, e in mine:
        body = profile_body(m, e, key)
        if body["name"] in seen:    # two efforts that map to the same one (Qwen)
            continue
        seen.add(body["name"])
        old = next((p for p in profiles if p.get("name") == body["name"]), None)
        if old:
            # keeps its settings, sets the current key
            body = {k: v for k, v in old.items() if k not in ("is_default", "api_key_hint")}
            body.update(id=int(old["id"]), api_key=key, streaming=True)
        else:
            made += 1
        api(c, "POST", "/api/llm/profiles", body)
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    first = prov["main"] if allowed is None or prov["main"] in allowed else allowed[0]
    main = next(p for p in profiles if p.get("name") == profile_name(first, "high"))
    active = next((p for p in profiles if p.get("is_default")), None)
    labels = tuple(p["label"] for p in PROVIDERS.values())
    # activate: this provider was asked for by name ("ARTEX per DeepSeek" / "ARTEX per API"), so
    # its main profile becomes the one tasks without an own profile use.
    mine_active = active and str(active.get("name", "")).startswith(label + " - ")
    if not active or not str(active.get("name", "")).startswith(labels) or (activate and not mine_active):
        api(c, "POST", "/api/llm/profiles/active", {"id": int(main["id"])})
        say(f"active ARTEX profile: {main['name']}")
    else:
        say(f"active ARTEX profile: {active['name']} (per task: choose the model in RE Start / the "
            "Kontrollzentrale, or the task's LLM settings in the console)")
    say(f"{label} profiles: {made} new, {len(seen) - made} updated with the key")
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    active = next((p for p in profiles if p.get("is_default")), None)
    if active and str(active.get("name", "")).startswith(label + " - "):
        say("failover: " + set_failover(c, provider, profiles, active, allowed))
    # one small request from ARTEX to the provider with this provider's main profile
    st, text = c.request("POST", "/api/llm/test", {"profile_id": int(main["id"])})
    try:
        res = json.loads(text)
    except ValueError:
        res = {"ok": False, "error": text[:300]}
    if st < 300 and res.get("ok"):
        say(f"API test from ARTEX ({main['name']}): ok")
    else:
        say(f"API test from ARTEX ({main['name']}) failed: {str(res.get('error') or text)[:300]}")
        if "401" in str(res.get("error")) or "403" in str(res.get("error")):
            say(f"the key is wrong or revoked: bash artex.sh {prov['new_sh']} / artex.ps1 {prov['new_ps']}")
        return 1
    return 0


BACKUP_PRIORITY = 100


def set_failover(c, provider: str, profiles: list, active: dict, allowed: list | None) -> str:
    """ARTEX's failover chain for API mode with this provider, and nothing of another provider in
    it: every profile is excluded from the chain except the active one and the provider's backup
    model (PROVIDERS[...]["backup"], "high" effort). ARTEX first retries the selected profile
    itself (its built-in retries: 3 connection attempts on timeouts/429/5xx, 2 on a broken or
    empty stream) and only then goes to the backup; with bind_fallback that also holds for a
    task with its own profile. No backup model: failover off. Returns what it did."""
    backup = None
    for m in PROVIDERS[provider].get("backup", ()):
        if allowed is not None and m not in allowed:
            continue
        name = profile_name(m, "high")
        cand = next((p for p in profiles if p.get("name") == name), None)
        if cand and str(MODELS[m][0]) != str(active.get("model")):
            backup = cand
            break
    keep = {str(active["id"])} | ({str(backup["id"])} if backup else set())
    for p in profiles:
        exclude = str(p["id"]) not in keep
        prio = BACKUP_PRIORITY if backup and p["id"] == backup["id"] else (
            0 if int(p.get("priority") or 0) == BACKUP_PRIORITY else int(p.get("priority") or 0))
        if bool(p.get("pool_exclude")) == exclude and int(p.get("priority") or 0) == prio:
            continue
        body = {k: v for k, v in p.items() if k not in ("is_default", "api_key_hint")}  # keeps its key
        body.update(id=int(p["id"]), pool_exclude=exclude, priority=prio)
        api(c, "POST", "/api/llm/profiles", body)
    on = backup is not None
    api(c, "PUT", "/api/settings", {"llm_pool_enabled": on, "llm_pool_bind_fallback": on})
    label = PROVIDERS[provider]["label"]
    if not on:
        return f"off (no backup model for {label}); no other provider's profile is used"
    return (f"the selected model is retried first, then {backup['name']}; "
            f"only {label} profiles are in the chain")


def claude_setup(c) -> str:
    """Claude Code engine: the active ARTEX profile must name a Claude model, because the
    launcher runs a task without its own profile with the active profile's model. After
    "ARTEX per DeepSeek" a DeepSeek/Qwen profile is active; "Claude Code - Opus 5.6 - high"
    takes its place, and ARTEX's failover (unused by this engine) is switched off."""
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    active = next((p for p in profiles if p.get("is_default")), None)
    if active and str(active.get("model", "")).startswith("claude"):
        return f"active profile {active['name']}"
    pid = ensure_profile(c, "opus", "high", profiles)
    api(c, "POST", "/api/llm/profiles/active", {"id": int(pid)})
    api(c, "PUT", "/api/settings", {"llm_pool_enabled": False, "llm_pool_bind_fallback": False})
    return f"active profile set to {profile_name('opus', 'high')}" + (f" (was {active['name']})" if active else "")


def ensure_standard_profiles(c) -> str:
    """The standard profiles of every model that can run now (API mode: providers with a key)."""
    profiles = (api(c, "GET", "/api/llm/profiles") or {}).get("profiles") or []
    before = len(profiles)
    models = available_models()
    for m, e in STANDARD_PROFILES:
        if m in models and (not api_mode() or read_api_key(provider_of(m))):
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
        model = ask("Model", list(available_models()), default_model())
        effort = ask("Effort", EFFORTS, "ARTEX profile default" if api_mode() else "Claude Code setting")
        if effort not in EFFORTS:
            effort = ""
    if not goal or goal == "full web security assessment":
        goal = WEB_GOAL
    web = web or "passive"
    c = client()
    profile_id = ensure_profile(c, model or default_model(), effort or "") if (model or effort) else ""
    tid = create_web_task(c, url, goal, a.name or f"{host} web {web} analysis", web, scope, profile_id)
    kz_mark(tid)
    say(f"task {tid} started for {url} ({web}, scope {', '.join(scope)}"
        + (f", {profile_name(model or default_model(), effort or '')}" if profile_id else ", ARTEX default profile")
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


FILE_INDEX = ROOT / "artex-claude" / "file-index.json"   # task folder file -> sha256 cache
PREV_EXTS = {".txt", ".md", ".json", ".py", ".ps1", ".sh", ".log", ".csv", ".yaml", ".yml", ".ini",
             ".cfg", ".toml", ".xml", ".html", ".patch", ".diff", ".c", ".h", ".rs", ".go", ".r2", ".gdt"}
PREV_MAX_FILE, PREV_MAX_TOTAL, MAX_SOURCES = 1 << 20, 32 << 20, 8
HISTORY_TEXT = (
    " Earlier runs on this program: {runs}. Build on them instead of starting over: their facts, intents and "
    "findings are inherited read-only on your blackboard (ARTEX source tasks), their notes, scripts and patches "
    "are copied to /workspace/previous/<task id>/ (FILES.txt there lists every file of that run, binaries "
    "included, with its path on the operator's host: {host}). Re-check what matters when the file is a "
    "different version. Ghidra Live may already hold the program from those runs with their renames and "
    "comments: call list_project_binaries first; reuse a program with the same file name whose SHA-256 "
    "(list_project_binary_metadata) matches {sha}; for a different version import this file next to it "
    "and use the old one to find the same functions quickly. The operator wants to see what you reuse: "
    "first post one re-tools live_note (German) that starts with \"Aus früheren Läufen:\" and names what you "
    "take over (which task, which findings/facts/notes/patches, the Ghidra import); prefix every later "
    "live_note that relies on an earlier result with \"[Lauf #<id>]\"; and give the final report a section "
    "\"Aus früheren Läufen übernommen\" that lists each reused result, whether you re-checked it, and what "
    "is new in this run.")
LIVE_LOG = Path(os.environ.get("RE_ENV_LOG", ROOT / "claude-live.log"))   # the RE-Protokoll window


def live_log(line: str) -> None:
    """Writes a line to the RE-Protokoll window (the re-tools live log)."""
    try:
        LIVE_LOG.parent.mkdir(parents=True, exist_ok=True)
        with LIVE_LOG.open("a", encoding="utf-8") as f:
            f.write(f"{time.strftime('%H:%M:%S')}  {line}\n")
    except OSError:
        pass


# --------------------------------------------------------------------------- which model works where
# Niklas (2026-12-15) wants to see when ARTEX's failover puts the backup model to work and for
# which agent (Main, Planner, Worker, Goals, Side Quests). ARTEX meters every LLM call in
# llm_usage (worker, model, profile, status); the pool (/api/llm/pool) says which profile is the
# selected one and whether it is blocked. Read only: nothing here changes ARTEX or a run.
AGENT_LABELS = {"main": "Main", "planner": "Planner", "worker": "Worker", "goals": "Goals",
                "btw": "Side Quests"}
BACKUP_RECENT = 600        # a backup call in the last 10 min counts as "Backup aktiv"
_MODEL_LABELS = {mid: label for mid, label in MODELS.values()}


def model_label(model: str) -> str:
    return _MODEL_LABELS.get(model or "", model or "?")


def llm_usage_last(tid: str, hours: int = 12) -> list[dict] | None:
    """The last LLM call of each agent of task TID, from ARTEX's database (local ARTEX only).
    None when the database cannot be read (ARTEX elsewhere, Docker down)."""
    if not re.fullmatch(r"\d+", str(tid or "")):
        return None
    sql = ("select distinct on (worker) coalesce(worker,''), coalesce(model,''), coalesce(profile_name,''), "
           "coalesce(status,''), extract(epoch from ts)::bigint from llm_usage "
           f"where task_id = '{tid}' and ts > now() - interval '{int(hours)} hours' "
           "order by worker, ts desc;")
    try:
        r = run(["docker", "compose", "-f", "docker-compose.yml", "exec", "-T", "postgres", "sh", "-c",
                 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -F "|" -f -'],
                cwd=ARTEX_DIR, timeout=20, input=sql)
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    rows = []
    for line in r.stdout.splitlines():
        f = line.split("|")
        if len(f) == 5 and f[4].isdigit():
            rows.append({"agent": f[0], "model": f[1], "profile": f[2], "status": f[3], "t": int(f[4])})
    return rows


def last_failover_reason(minutes: int = 30) -> str:
    """Why ARTEX switched last (its "[llmpool] LLM failover ... reason=" log line), shortened."""
    try:
        r = run(["docker", "compose", "-f", "docker-compose.yml", "logs", "--since", f"{minutes}m", "artex"],
                cwd=ARTEX_DIR, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return ""
    lines = [ln for ln in (r.stdout or "").splitlines() if "LLM failover from_profile" in ln]
    m = re.search(r'reason="(.*)"\s*$', lines[-1]) if lines else None
    return failover_reason_text(m.group(1)) if m else ""


def failover_reason_text(reason: str) -> str:
    low = reason.lower()
    for key, text in (("resolve", "AI/ML API nicht erreichbar (DNS, Internet weg?)"),
                      ("timeout", "keine Antwort (Zeitüberschreitung)"), ("deadline", "keine Antwort (Zeitüberschreitung)"),
                      ("429", "Rate-Limit (429)"), ("401", "Schlüssel abgelehnt (401)"), ("402", "Guthaben leer (402)"),
                      ("403", "nicht erlaubt (403)"), ("connection refused", "Verbindung abgelehnt"),
                      ("eof", "Verbindung abgebrochen")):
        if key in low:
            return text
    m = re.search(r"\b(5\d\d)\b", reason)
    return f"Serverfehler ({m.group(1)})" if m else reason.replace('\\"', '"')[:120]


def llm_state(pool: dict | None, rows: list[dict] | None, now: float | None = None) -> dict:
    """Which model each agent of the task used last, and whether the backup is at work."""
    now = now or time.time()
    chain = [m for m in (pool or {}).get("chain") or [] if not m.get("excluded")]
    sel = next((m for m in chain if m.get("active")), chain[0] if chain else None)
    primary = sel.get("model") if sel else ""
    out = {"primary": {"model": primary, "label": model_label(primary), "profile": sel.get("name") if sel else "",
                       "state": sel.get("state", "ok") if sel else "",
                       "cooldown": int(sel.get("cooldown_secs") or 0) if sel else 0},
           "backups": [{"model": m.get("model"), "label": model_label(m.get("model")), "state": m.get("state", "ok")}
                       for m in chain if m is not sel],
           "pool": bool((pool or {}).get("enabled")), "agents": [], "usage": rows is not None}
    order = list(AGENT_LABELS)
    for r in sorted(rows or [], key=lambda r: (order.index(r["agent"]) if r["agent"] in order else 99, r["agent"])):
        backup = bool(primary) and r["model"] != primary
        out["agents"].append({"key": r["agent"], "label": AGENT_LABELS.get(r["agent"], r["agent"] or "?"),
                              "model": r["model"], "model_label": model_label(r["model"]), "profile": r["profile"],
                              "status": r["status"], "t": r["t"], "backup": backup,
                              "recent": now - r["t"] < BACKUP_RECENT})
    on_backup = [a for a in out["agents"] if a["backup"] and a["recent"]]
    out["blocked"] = out["primary"]["state"] not in ("", "ok")
    out["backup_active"] = bool(on_backup) or out["blocked"]
    out["backup_agents"] = [a["label"] for a in on_backup]
    return out


def llm_events(prev: dict | None, cur: dict) -> list[dict]:
    """What changed since the last look: an agent switched to the backup or back, the selected
    model got blocked or free again. The first look reports agents already on the backup."""
    ev = []
    before = {a["key"]: a for a in (prev or {}).get("agents", [])}
    p = cur["primary"]["label"]
    for a in cur["agents"]:
        b = before.get(a["key"])
        if b and b["t"] == a["t"]:
            continue
        if a["backup"] and a["recent"] and (b is None or not b["backup"]):
            ev.append({"kind": "backup", "agent": a["label"], "model": a["model_label"], "t": a["t"],
                       "text": f"Backup springt ein: {a['label']} arbeitet mit {a['model_label']} statt {p}"})
        elif b and b["backup"] and not a["backup"]:
            ev.append({"kind": "back", "agent": a["label"], "model": a["model_label"], "t": a["t"],
                       "text": f"{a['label']} arbeitet wieder mit {a['model_label']}"})
    was_blocked = bool((prev or {}).get("blocked"))
    if cur["blocked"] and not was_blocked:
        mins = max(1, round(cur["primary"]["cooldown"] / 60))
        ev.append({"kind": "blocked", "model": p, "t": int(time.time()),
                   "text": f"{p} ist gesperrt (noch etwa {mins} min), ARTEX nimmt das Backup"})
    elif was_blocked and not cur["blocked"] and prev:
        ev.append({"kind": "free", "model": p, "t": int(time.time()), "text": f"{p} ist wieder frei"})
    return ev


def run_label(r: dict) -> str:
    return f"Task {r['id']} ({'gleiche Datei' if r['same'] else 'andere Version: ' + r['file']}, {r['status']})"


def history_details(c, runs: list[dict]) -> None:
    """Adds the findings count of each earlier run (r["findings"]) for the summary."""
    for r in runs:
        try:
            f = (api(c, "GET", f"/api/tasks/{r['id']}") or {}).get("findings") or {}
            r["findings"] = sum(int(v or 0) for v in f.values())
        except Exception:  # noqa: BLE001
            r["findings"] = None


GENERIC_NAMES = {"setup", "install", "installer", "app", "main", "program", "sample", "test", "target",
                 "payload", "update", "updater", "launcher", "client", "server", "service", "lib", "libmain"}


def sha256_file(path: Path) -> str:
    import hashlib
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def program_key(name: str) -> str:
    """File name without extension, version numbers and setup words: spool-0.2.3-beta.1_x64-setup.exe -> spool."""
    stem = Path(name).name.lower()
    stem = re.sub(r"\.(exe|dll|msi|dmg|pkg|app|zip|apk|aab|ipa|bin|elf|so|dylib|appimage|deb|rpm)$", "", stem)
    stem = re.split(r"[-_ .]v?\d+(?:\.\d+)+", stem)[0]
    words = r"setup|installer|install|x64|x86|amd64|arm64|win64|win32|portable|beta|alpha|rc\d*|" \
            r"patched|unpacked|dumped|mod|modified|cracked|orig|original|copy|old|new|signed|unsigned"
    while True:
        shorter = re.sub(rf"[-_ .\(](?:{words})\)?$", "", stem)
        if shorter == stem:
            break
        stem = shorter
    return stem.strip("-_ .")


def related_tasks(c, file: Path) -> list[dict]:
    """Earlier ARTEX tasks whose task folder holds the same file (sha256) or another version of the
    same program, newest first: [{"id", "name", "status", "file", "same"}]."""
    try:
        tasks = (api(c, "GET", "/api/tasks") or {}).get("tasks") or []
    except Exception:  # noqa: BLE001
        return []
    try:
        index = json.loads(FILE_INDEX.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        index = {}
    want_sha, want_key = sha256_file(file), program_key(file.name)
    if want_key in GENERIC_NAMES or len(want_key) < 3:   # setup.exe, app.exe: only the same file counts
        want_key = ""
    out = []
    for t in tasks:
        tid = str(t.get("id"))
        folder = TASKS_DIR / tid
        if not folder.is_dir():
            continue
        best = None
        for f in folder.iterdir():
            if not f.is_file() or f.stat().st_size < 1024:
                continue
            st = f.stat()
            k = f"{f}|{st.st_size}|{int(st.st_mtime)}"
            if k not in index:
                index[k] = sha256_file(f)
            if index[k] == want_sha:
                best = {"file": f.name, "same": True}
                break
            if program_key(f.name) == want_key and want_key:
                best = best or {"file": f.name, "same": False}
        if best:
            out.append({"id": tid, "name": t.get("name") or "", "status": t.get("status") or "", **best,
                        "created": t.get("created_unix") or 0})
    try:
        FILE_INDEX.parent.mkdir(parents=True, exist_ok=True)
        FILE_INDEX.write_text(json.dumps(index), encoding="utf-8")
    except OSError:
        pass
    out.sort(key=lambda r: (not r["same"], -int(r["created"] or 0)))
    return out[:MAX_SOURCES]


def copy_previous(tid: str, runs: list[dict]) -> None:
    """Copies the text results (notes, scripts, patches) of earlier runs into the new task folder
    (/workspace/previous/<id>/), lists every file of those runs in FILES.txt there, sets
    r["copied"]/r["files"] and writes previous/README.md, the overview for the operator."""
    total = 0
    for r in runs:
        src, dst = TASKS_DIR / r["id"], TASKS_DIR / tid / "previous" / r["id"]
        dst.mkdir(parents=True, exist_ok=True)
        listing, copied = [], []
        for f in sorted(src.rglob("*")):
            rel = f.relative_to(src)
            if not f.is_file() or rel.parts[0] == "previous":
                continue
            size = f.stat().st_size
            listing.append(f"{size:>12}  {rel.as_posix():<60}  {f}")
            if f.suffix.lower() in PREV_EXTS and size <= PREV_MAX_FILE and total + size <= PREV_MAX_TOTAL:
                try:
                    (dst / rel).parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(f, dst / rel)
                except OSError:   # locked or vanished: FILES.txt still lists it
                    continue
                total += size
                copied.append(rel.as_posix())
        r["copied"], r["files"] = copied, len(listing)
        (dst / "FILES.txt").write_text(
            f"Task {r['id']} ({r['name']}, {r['status']}, {'same file' if r['same'] else 'other version: ' + r['file']})\n"
            f"size          path in that run (/workspace/...)                             path on the operator's host\n"
            + "\n".join(listing) + "\n", encoding="utf-8")
    lines = [f"# Task {tid}: Ergebnisse früherer Läufe", "",
             "Diese Läufe stehen dem neuen Task zur Verfügung. Ihre Findings und Fakten erscheinen in der "
             "ARTEX-Konsole mit dem Hinweis \"Source #<id> · read-only\"; was die Agenten davon nutzen, "
             "steht im RE-Protokoll (Zeilen mit \"Aus früheren Läufen\" und \"[Lauf #<id>]\") und im "
             "Abschlussbericht (Abschnitt \"Aus früheren Läufen übernommen\").", ""]
    for r in runs:
        n = r.get("findings")
        lines.append(f"## {run_label(r)}: {r['name']}")
        lines.append(f"- Findings: {n if n is not None else '?'}, Dateien im Lauf: {r.get('files', 0)}, "
                     f"kopiert nach previous/{r['id']}/: {len(r.get('copied', []))}")
        lines += [f"  - {p}" for p in r.get("copied", [])[:50]]
        if len(r.get("copied", [])) > 50:
            lines.append(f"  - ... und {len(r['copied']) - 50} weitere (siehe FILES.txt)")
        lines.append("")
    (TASKS_DIR / tid / "previous" / "README.md").write_text("\n".join(lines), encoding="utf-8")


def create_task(c, file: Path, goal: str, name: str, mode: str = "static", profile_id: str = "",
                own_net: bool = False, scope: list[str] | None = None, auto_approve: bool = False,
                history: list[dict] | None = None, trusted: bool = False, extras: list[Path] | None = None) -> str:
    if api_mode():  # ARTEX's own agents: no host tools (re-tools, Ghidra Live) in this mode
        desc = (f"Reverse-engineering analysis ({mode}) of {file.name}. In the sandbox it is /workspace/{file.name} "
                f"(the operator's original: {file}). Use ARTEX's own tools (sandbox, Ghidra). " + MODE_TEXT[mode])
    else:
        desc = (f"Reverse-engineering analysis ({mode}) of {file.name}. In the sandbox it is /workspace/{file.name}; "
                f"on the operator's host the same file is {TASKS_DIR}{os.sep}<task id>{os.sep}{file.name} (the original: {file}), "
                "readable by the host tools re-tools (file_info, detect_it_easy, strings, floss, capa, yara_scan, entropy_map, "
                "find_embedded, hexdump, radare2) and Ghidra Live. " + MODE_TEXT[mode])
    extras = [x for x in (extras or []) if x.is_file() and x.name != file.name]
    if extras:
        desc += (f" The operator added {len(extras)} more file(s) that belong to it, next to it in the same folder "
                 f"(/workspace/<name>): {', '.join(x.name for x in extras[:40])}"
                 + (" ..." if len(extras) > 40 else "") + ". Analyse them together with the main file.")
    scope = scope or []
    if own_net:
        desc += OWN_NET_TEXT.format(tasks=f"{TASKS_DIR}{os.sep}<task id>{os.sep}downloads",
                                    scope=", ".join(scope) or "none yet",
                                    approve=AUTO_TEXT if auto_approve else MANUAL_TEXT)
    if trusted:
        desc += (f" {file.name} is on the operator's workspace trusted list (the operator marked it as their own "
                 "program), so the Windows Sandbox may get network for it via show_window(network=True) when a "
                 "step needs it; do not ask the operator to trust it again.")
    history = history or []
    if history:
        runs = ", ".join(f"task {r['id']} ({'same file' if r['same'] else 'other version ' + r['file']}, {r['status']})"
                         for r in history)
        desc += HISTORY_TEXT.format(runs=runs, host=f"{TASKS_DIR}{os.sep}<id>", sha=sha256_file(file))
    body = {"name": name, "description": desc, "goal": f"[targetless] {goal}", "timeout_seconds": 3 * 3600}
    if history:
        body["source_task_ids"] = [r["id"] for r in history]   # ARTEX: facts/findings inherited read-only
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
    for x in extras:
        if not (dst / x.name).exists():
            shutil.copy2(x, dst / x.name)
    if history:
        copy_previous(tid, history)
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


def kz_mark(tid: str) -> None:
    """A line the Kontrollzentrale reads to switch to the new task."""
    if os.environ.get("RE_ENV_KZ"):
        print(f"@kz task={tid}", flush=True)


def open_console(tid: str = "") -> None:
    """Opens the ARTEX console in the default browser: the task's page if given."""
    url = f"{ARTEX_URL}/function/tasks/detail?id={tid}" if tid else ARTEX_URL
    try:
        ok = webbrowser.open(url)
    except Exception:  # noqa: BLE001
        ok = False
    say(f"ARTEX console {'opened' if ok else 'could not be opened, open it yourself'}: {url}")


def watch_models(c, tid: str, prev: dict | None) -> dict | None:
    """Says when the backup model takes over for an agent of task TID, and when it gives back."""
    try:
        cur = llm_state(api(c, "GET", "/api/llm/pool"), llm_usage_last(tid))
    except Exception:  # noqa: BLE001
        return prev
    for e in llm_events(prev, cur):
        why = last_failover_reason() if e["kind"] in ("backup", "blocked") else ""
        line = e["text"] + (f" (Grund: {why})" if why else "")
        say(line)
        live_log(f"[Modell] {line}")
    return cur


def watch(tid: str) -> None:
    c = client()
    say(f"watching task {tid}: {ARTEX_URL} (Ctrl+C stops watching, not the task)")
    last, seen, down, decided = None, set(), set(), set()
    llm_prev = None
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
            llm_prev = watch_models(c, tid, llm_prev)
            items = (api(c, "GET", f"/api/exploration/findings?task_id={tid}&page=1&limit=200") or {})
            for it in items.get("items", []) if isinstance(items, dict) else []:
                if it.get("id") not in seen:
                    seen.add(it.get("id"))
                    src = f" (from earlier run, task {it.get('source_task_id')})" if it.get("inherited") else ""
                    say(f"  finding [{it.get('severity')}] {it.get('name')}{src}")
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
    ap.add_argument("--model", help="opus, sonnet, mythos, haiku, deepseek (API mode with AI/ML API) or a model id")
    ap.add_argument("--effort", choices=EFFORTS)
    ap.add_argument("--profiles", action="store_true", help="create the model/effort profiles in ARTEX")
    ap.add_argument("--api-setup", action="store_true",
                    help="API mode: store the Anthropic API key and set up the Anthropic API profiles")
    ap.add_argument("--new-api-key", action="store_true", help="with --api-setup: ask for the key again")
    ap.add_argument("--claude-setup", action="store_true",
                    help="Claude Code engine: make a Claude profile the active one again (artex.sh / artex.ps1 run it)")
    ap.add_argument("--provider", choices=["auto", *PROVIDERS], default="auto",
                    help="with --api-setup: anthropic, aimlapi (AI/ML API, DeepSeek V4.1 Flash) or auto "
                         "(default: every provider whose key is stored, Anthropic when none is; "
                         "with --new-api-key Anthropic)")
    ap.add_argument("--web", choices=["passive", "active", "auto"])
    ap.add_argument("--scope", action="append")
    ap.add_argument("--authorized", action="store_true")
    ap.add_argument("--name")
    ap.add_argument("--own", action="store_true")
    ap.add_argument("--auto-approve", dest="auto_approve", action=argparse.BooleanOptionalAction, default=None)
    ap.add_argument("--no-watch", action="store_true")
    ap.add_argument("--no-browser", action="store_true", help="do not open the ARTEX console in the browser")
    ap.add_argument("--no-history", action="store_true", help="do not build on earlier runs of this program")
    ap.add_argument("--watch", metavar="TASK_ID")
    ap.add_argument("--complete", metavar="TASK_ID", help="mark a task done by hand (e.g. a paused one); results stay")
    ap.add_argument("--with", dest="extras", action="append", metavar="FILE",
                    help="more files that belong to FILE (DLLs, configs); copied next to it into the task")
    ap.add_argument("--no-preflight", action="store_true",
                    help="skip the suite check (the Kontrollzentrale checked it a moment ago)")
    a = ap.parse_args()
    if a.complete:
        try:
            api(client(), "POST", f"/api/tasks/{a.complete}/control", {"action": "complete"})
        except Exception as e:  # noqa: BLE001
            say(f"task {a.complete} not completed: {e}")
            return 1
        say(f"task {a.complete} is done now; its findings, facts, files and report stay")
        return 0
    if a.claude_setup:
        if engine() != "claude":
            return 0
        try:
            say(f"Claude Code engine: {claude_setup(client())}")
            return 0
        except Exception as e:  # noqa: BLE001
            say(f"Claude Code profile not set: {e}")
            return 1
    if a.api_setup:
        try:
            if a.provider != "auto":
                return api_setup(a.new_api_key, a.provider, activate=True)
            provs = [] if a.new_api_key else [p for p in PROVIDERS if read_api_key(p)]
            return max(api_setup(a.new_api_key, p) for p in (provs or ["anthropic"]))
        except Exception as e:  # noqa: BLE001
            say(f"API setup failed: {e}")
            return 1
    if api_mode():
        say(f"ARTEX engine: {engine()} (ARTEX's own agents call the LLM API; no Claude Code launcher)")
    if a.no_preflight:
        say("suite check skipped (--no-preflight)")
    elif not preflight():
        say("the suite is not ready (see !! above)")
        return 1
    try:
        say(f"ARTEX model/effort profiles: {ensure_standard_profiles(client())}")
        if engine() == "claude":
            say(f"Claude Code engine: {claude_setup(client())}")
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
        model = ask("Model", list(available_models()), default_model())
        effort = ask("Effort", EFFORTS, "ARTEX profile default" if api_mode() else "Claude Code setting")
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
    profile_id = ensure_profile(c, model or default_model(), effort or "") if (model or effort) else ""
    trusted = False
    if a.own and WIN:
        res = workspace("trust", str(f), timeout=60)
        say(res)
        trusted = "is on the trusted list" in res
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
    history = [] if a.no_history else related_tasks(c, f)
    if a.no_history:
        say("earlier runs: not used (--no-history)")
    elif not history:
        say("earlier runs: none for this program")
    if history:
        history_details(c, history)
        say("earlier runs of this program:")
        for r in history:
            n = r.get("findings")
            say(f"  {run_label(r)}: {r['name']}, {n if n is not None else '?'} findings")
        if interactive and ask("Build on them (inherit their facts/findings, notes, Ghidra import)?", ["y", "n"], "y") != "y":
            history = []
    extras = [Path(x).expanduser().resolve() for x in (a.extras or [])]
    missing = [str(x) for x in extras if not x.is_file()]
    if missing:
        say(f"not found: {', '.join(missing)}")
        return 1
    tid = create_task(c, f, goal, a.name or f"{f.name} {mode} analysis", mode, profile_id, own_net, scope,
                      auto_approve, history, trusted, extras)
    if extras:
        say(f"also in the task folder: {', '.join(x.name for x in extras)}")
    if history:
        say(f"task {tid} builds on task(s) {', '.join(r['id'] for r in history)}:")
        for r in history:
            say(f"  {run_label(r)}: findings/facts inherited read-only, "
                f"{len(r.get('copied', []))} of {r.get('files', 0)} files copied to previous/{r['id']}/")
        say(f"  overview: {TASKS_DIR / tid / 'previous' / 'README.md'}; in the console inherited results "
            "carry \"Source #<id>\", the agents mark reuse in the RE-Protokoll with [Lauf #<id>]")
        live_log(f"# Task {tid} baut auf früheren Läufen auf: " + "; ".join(
            f"{run_label(r)}, {r.get('findings', '?')} Findings, {len(r.get('copied', []))} Dateien kopiert"
            for r in history))
        live_log(f"# Übersicht: {TASKS_DIR / tid / 'previous' / 'README.md'}")
    if own_net:
        say(f"the agents may contact the program's own servers read-only: {', '.join(scope) or 'none given'}; "
            "they find the others in the program. "
            + ("Uncritical ones are approved automatically, the rest waits for you in the ARTEX console (Approvals)"
               if auto_approve else "Each new host waits for your approval in the ARTEX console (Approvals)"))
    kz_mark(tid)
    say(f"task {tid} started for {f.name} ({mode}"
        + (f", {profile_name(model or default_model(), effort or '')}" if profile_id else ", ARTEX default profile")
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
