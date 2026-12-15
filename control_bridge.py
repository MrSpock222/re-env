"""Bridge between the Kontrollzentrale desktop app and the re-env suite.

The app starts this once and talks to it over stdin/stdout, one JSON object per line:

  request   {"id": 1, "cmd": "status", "args": {...}}
  answer    {"id": 1, "ok": true, "result": ...}   or   {"id": 1, "ok": false, "error": "..."}
  event     {"event": "preflight", ...}             (pushed while a command runs)

Commands
  hello                      platform, paths, ARTEX address, models (those that can run now) and efforts
  status                     cheap health of every part (Docker cached 20 s), sandbox state,
                             open agent runs in ARTEX
  preflight                  RE Start's checks in order, starting what is missing; one
                             "preflight" event per part, then the summary
  tasks                      ARTEX tasks, newest first
  task {id}                  one task: status, goals, findings counts, newest findings,
                             approvals waiting for the operator
  history {file}             earlier runs of the same program (RE Start's rules)
  inspect {path}             file or folder facts for the form (size, sha256, kind)
  complete {id}              mark a task done by hand (results stay)
  show {tool, file}          bring a tool's real window to the front (for interacting)
  profiles                   make sure the model/effort profiles exist in ARTEX
  gui_status                 the tool container (re_gui.py): running, url, image
  gui_start / gui_stop       start (builds the image first if needed; "gui" events with the
                             build output) / stop it
  gui_windows                tool windows in the container
  gui_raise {id}             bring one to the front
  gui_pin {tool}             the operator's choice in the monitor ("" = follow the agents)

Everything that decides what an analysis may do (modes, scope, blocked hosts, network,
trusted list) stays in re_start.py and workspace.py; the app starts analyses through
re_start.py itself. This file only reads state and runs the same checks.
"""
from __future__ import annotations

import json
import os
import platform
import re
import sys
import threading
import time
import traceback
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
# re_start.py lives next to this file in ~/re-env; the copy inside the app finds it there
sys.path[:0] = [str(HERE), os.environ.get("RE_ENV_HOME", str(Path.home() / "re-env"))]
os.environ.setdefault("RE_ENV_KZ", "1")   # re_start: the app shows the log, no log window

import re_start as rs  # noqa: E402

MAX_FOLDER_FILES = 150   # one task gets them all via re_start --with; keeps the command line short
_out = threading.Lock()
_client = None
_client_lock = threading.Lock()
_docker = {"t": 0.0, "up": False}
_retools = {"t": 0.0, "res": "noch nicht geprüft"}


def emit(obj: dict) -> None:
    line = json.dumps(obj, default=str, ensure_ascii=False)
    with _out:
        sys.stdout.write(line + "\n")
        sys.stdout.flush()


def client():
    global _client
    with _client_lock:
        if _client is None:
            _client = rs.client()
        return _client


def api(method: str, path: str, body=None):
    global _client
    try:
        return rs.api(client(), method, path, body)
    except Exception:
        with _client_lock:
            _client = None   # log in again next time (password changed, ARTEX restarted)
        raise


# --------------------------------------------------------------------------- commands
def cmd_hello(_a: dict) -> dict:
    return {
        "platform": "windows" if rs.WIN else ("macos" if rs.MAC else sys.platform),
        "arch": platform.machine(),
        "root": str(rs.ROOT),
        "tasks_dir": str(rs.TASKS_DIR),
        "artex_url": rs.ARTEX_URL,
        "python": sys.executable,
        "re_start": str(HERE / "re_start.py"),
        "models": [{"key": k, "id": v[0], "label": v[1]} for k, v in rs.available_models().items()],
        "efforts": rs.EFFORTS,
        "installed": (rs.ARTEX_DIR / "docker-compose.claude.yml").is_file(),
        "password": (rs.ARTEX_DIR / ".claude-mcp").is_file(),
    }


def _docker_up() -> bool:
    if time.time() - _docker["t"] > 20:
        _docker["up"] = rs.docker_up()
        _docker["t"] = time.time()
    return _docker["up"]


def _workspace_status() -> dict:
    if not rs.WIN:
        return {"kind": "macos", "detail": "Tools laufen direkt auf dem Mac"}
    try:
        st = json.loads(rs.workspace("status", timeout=20) or "{}")
    except Exception as e:  # noqa: BLE001
        return {"kind": "sandbox", "open": False, "detail": str(e)}
    return {"kind": "sandbox", "open": bool(st.get("sandbox_open")), "network": bool(st.get("network")),
            "network_until": st.get("network_until"), "trusted_files": st.get("trusted_files", 0),
            "agent": st.get("agent") or {}}


def cmd_status(_a: dict) -> dict:
    artex = rs.artex_up()
    parts = [
        {"key": "docker", "name": "Docker", "ok": _docker_up()},
        {"key": "artex", "name": "ARTEX", "ok": artex, "detail": rs.ARTEX_URL},
        ({"key": "launcher", "name": "ARTEX per API", "ok": True, "detail": "kein Claude-Launcher nötig"}
         if rs.api_mode() else {"key": "launcher", "name": "Claude-Launcher", "ok": rs.launcher_running()}),
        {"key": "retools", "name": "re-tools", "ok": (rs.ROOT / "re_mcp.py").is_file()
         and _retools["res"] in ("ok", "noch nicht geprüft"),
         "detail": _retools["res"] if _retools["res"] != "ok" else "Selbsttest ok"},
        {"key": "ghidra", "name": "Ghidra Live", "ok": rs.http_up(rs.GHIDRA_URL, 2)},
    ]
    ws = _workspace_status()
    if ws["kind"] == "sandbox":
        net = "mit Netz" + (f" bis {ws['network_until']}" if ws.get("network_until") else "") if ws.get("network") else "offline"
        parts.append({"key": "workspace", "name": "Sandbox", "ok": ws["open"],
                      "detail": net if ws["open"] else "geschlossen"})
    runs, engine = [], None
    if artex:
        try:
            st = client().status()
            engine = st.get("engine")
            runs = st.get("runs") or []
        except Exception as e:  # noqa: BLE001
            engine = f"error: {e}"
    return {"parts": parts, "workspace": ws, "engine": engine, "runs": runs, "t": time.time()}


def cmd_preflight(_a: dict) -> dict:
    ok = True
    for name, fn, required in rs.CHECKS:
        emit({"event": "preflight", "name": name, "state": "running"})
        try:
            res = fn()
        except Exception as e:  # noqa: BLE001
            res = f"error: {e}"
        good = res in ("ok", "started") or res.startswith(("workspace open", "workspace already", "macOS", "in der"))
        if name == "re-tools":
            _retools.update(t=time.time(), res="ok" if good else res)
        if name == "Docker":
            _docker.update(t=time.time(), up=good)
        emit({"event": "preflight", "name": name, "state": "ok" if good else ("error" if required else "warn"),
              "detail": res})
        ok = ok and (good or not required)
    prof = ""
    if ok:
        try:
            prof = rs.ensure_standard_profiles(client())
        except Exception as e:  # noqa: BLE001
            prof = f"error: {e}"
    return {"ok": ok, "profiles": prof, "t": time.time()}


def _counts(f) -> dict:
    return {k: int(v or 0) for k, v in (f or {}).items()} if isinstance(f, dict) else {}


def cmd_tasks(_a: dict) -> list:
    tasks = (api("GET", "/api/tasks") or {}).get("tasks") or []
    out = [{"id": str(t.get("id")), "name": t.get("name") or "", "status": t.get("status") or "",
            "goals_met": t.get("goals_met"), "goals_total": t.get("goals_total"),
            "findings": _counts(t.get("findings")), "created": t.get("created_unix") or 0}
           for t in tasks]
    out.sort(key=lambda t: -int(t["created"] or 0))
    return out


def cmd_task(a: dict) -> dict:
    tid = str(a["id"])
    t = api("GET", f"/api/tasks/{tid}") or {}
    items = api("GET", f"/api/exploration/findings?task_id={tid}&page=1&limit=200") or {}
    items = items.get("items", []) if isinstance(items, dict) else []
    findings = [{"id": it.get("id"), "name": it.get("name"), "severity": (it.get("severity") or "info").lower(),
                 "inherited": bool(it.get("inherited")), "source": it.get("source_task_id")} for it in items]
    pending = []
    try:
        for p in (api("GET", "/api/intercept/pending") or {}).get("pending") or []:
            if str(p.get("task_id")) == tid:
                pending.append({"id": p.get("id"), "target": p.get("target_key") or p.get("tool_name"),
                                "reason": ((p.get("reason") or "").splitlines() or [""])[0][:200]})
    except Exception:  # noqa: BLE001
        pass
    auto = []
    try:
        if rs.APPROVALS_LOG.is_file():
            for line in rs.APPROVALS_LOG.read_text(encoding="utf-8").splitlines()[-400:]:
                try:
                    e = json.loads(line)
                except ValueError:
                    continue
                if str(e.get("task")) == tid:
                    auto.append({"target": e.get("target"), "decision": e.get("decision"), "reason": e.get("reason")})
    except OSError:
        pass
    folder = rs.TASKS_DIR / tid
    return {"id": tid, "name": t.get("name") or "", "status": t.get("status") or "",
            "description": t.get("description") or "", "goal": t.get("goal") or "",
            "goals_met": t.get("goals_met"), "goals_total": t.get("goals_total"),
            "findings": _counts(t.get("findings")), "items": findings[:100], "pending": pending,
            "auto_approvals": auto[-20:], "folder": str(folder), "folder_exists": folder.is_dir(),
            "sources": t.get("source_task_ids") or []}


def cmd_history(a: dict) -> list:
    f = Path(a["file"]).expanduser()
    if not f.is_file():
        return []
    runs = rs.related_tasks(client(), f)
    rs.history_details(client(), runs)
    return runs


def cmd_inspect(a: dict) -> dict:
    p = Path(a["path"]).expanduser()
    if p.is_dir():
        # a dropped folder: its files become targets, programs first (the form picks the main one)
        files = []
        for x in sorted(p.rglob("*")):
            if x.is_file() and not any(part.startswith(".") for part in x.relative_to(p).parts):
                files.append(x)
            if len(files) > 400:
                break
        prog = re.compile(r"\.(exe|dll|sys|app|apk|dmg|msi|elf|bin|so|dylib|jar)$", re.I)
        files.sort(key=lambda x: (not prog.search(x.name), len(x.relative_to(p).parts), x.name.lower()))
        keep = files[:MAX_FOLDER_FILES]
        return {"path": str(p), "kind": "folder", "name": p.name, "more": len(files) > len(keep),
                "entries": [{"path": str(x.resolve()), "name": str(x.relative_to(p)), "size": x.stat().st_size,
                             "sha256": rs.sha256_file(x) if x.stat().st_size < (256 << 20) else ""} for x in keep]}
    if not p.is_file():
        url = rs.as_url(str(a["path"]))
        if url:
            import urllib.parse
            host = urllib.parse.urlsplit(url).hostname or ""
            return {"path": url, "kind": "url", "name": host, "blocked": rs.blocked(host)}
        return {"path": str(p), "kind": "missing", "name": p.name}
    return {"path": str(p.resolve()), "kind": "file", "name": p.name, "size": p.stat().st_size,
            "sha256": rs.sha256_file(p), "program": rs.program_key(p.name)}


def cmd_complete(a: dict) -> str:
    api("POST", f"/api/tasks/{a['id']}/control", {"action": "complete"})
    return f"Task {a['id']} ist erledigt; Findings, Fakten, Dateien und Bericht bleiben"


def cmd_show(a: dict) -> str:
    tool = str(a.get("tool") or "")
    if tool not in ("ghidra", "die", "imhex", "x64dbg", "x32dbg", "procmon", "procexp", "explorer", "sandbox"):
        raise ValueError(f"unknown tool {tool}")
    env_before = os.environ.get("RE_ENV_FORCE_FRONT")
    os.environ["RE_ENV_FORCE_FRONT"] = "1"   # the operator asked: really bring it to the front
    try:
        if tool == "sandbox":
            return rs.ensure_workspace() if rs.WIN else "macOS: keine Sandbox"
        args = ["show", tool] + ([str(a["file"])] if a.get("file") else [])
        return rs.workspace(*args, timeout=120)
    finally:
        if env_before is None:
            os.environ.pop("RE_ENV_FORCE_FRONT", None)
        else:
            os.environ["RE_ENV_FORCE_FRONT"] = env_before


def cmd_profiles(_a: dict) -> str:
    return rs.ensure_standard_profiles(client())


# ------------------------------------------------------------------ tool container
def _gui():
    import re_gui
    return re_gui


def cmd_gui_status(_a: dict) -> dict:
    g = _gui()
    if not _docker_up():
        return {"state": "no-docker", "running": False, "url": g.URL}
    return g.status()


def cmd_gui_start(_a: dict) -> str:
    g = _gui()
    r = rs.ensure_docker()
    if r not in ("ok", "started"):
        raise RuntimeError(f"Docker: {r}")
    _docker["t"] = 0.0
    return g.start(log=lambda line: emit({"event": "gui", "line": str(line)}))


def cmd_gui_stop(_a: dict) -> str:
    return _gui().stop()


def cmd_gui_windows(_a: dict) -> list:
    g = _gui()
    return g.windows() if g.running() else []


def cmd_gui_raise(a: dict) -> str:
    return _gui().raise_window(str(a.get("id") or ""))


def cmd_gui_pin(a: dict) -> str:
    return _gui().pin(str(a.get("tool") or ""))


_llm_prev: dict[str, dict] = {}


def cmd_llm(a: dict) -> dict:
    """Which model each agent of the task used last and whether the backup is at work (Niklas'
    wish 2026-12-15). Switches since the last call come back as events and go to the RE-Protokoll."""
    tid = str(a.get("task") or "")
    cur = rs.llm_state(api("GET", "/api/llm/pool"), rs.llm_usage_last(tid) if tid else None)
    cur["task"] = tid
    events = rs.llm_events(_llm_prev.get(tid), cur) if tid else []
    if tid:
        _llm_prev[tid] = cur
    why = rs.last_failover_reason() if any(e["kind"] in ("backup", "blocked") for e in events) else ""
    for e in events:
        if why and e["kind"] in ("backup", "blocked"):
            e["reason"] = why
        rs.live_log(f"[Modell] Task {tid}: {e['text']}" + (f" (Grund: {e['reason']})" if e.get("reason") else ""))
    if cur["backup_active"] and why:
        cur["reason"] = why
    cur["events"] = events
    return cur


COMMANDS = {
    "hello": cmd_hello, "status": cmd_status, "preflight": cmd_preflight, "tasks": cmd_tasks,
    "task": cmd_task, "history": cmd_history, "inspect": cmd_inspect, "complete": cmd_complete,
    "show": cmd_show, "profiles": cmd_profiles, "llm": cmd_llm,
    "gui_status": cmd_gui_status, "gui_start": cmd_gui_start, "gui_stop": cmd_gui_stop,
    "gui_windows": cmd_gui_windows, "gui_raise": cmd_gui_raise, "gui_pin": cmd_gui_pin,
}


def handle(req: dict) -> None:
    rid, cmd = req.get("id"), req.get("cmd")
    fn = COMMANDS.get(cmd)
    if not fn:
        emit({"id": rid, "ok": False, "error": f"unknown command {cmd}"})
        return
    try:
        emit({"id": rid, "ok": True, "result": fn(req.get("args") or {})})
    except Exception as e:  # noqa: BLE001
        emit({"id": rid, "ok": False, "error": f"{type(e).__name__}: {e}",
              "trace": traceback.format_exc(limit=3) if os.environ.get("KZ_DEBUG") else None})


def main() -> None:
    for stream in (sys.stdin, sys.stdout):
        try:
            stream.reconfigure(encoding="utf-8")
        except (AttributeError, ValueError):
            pass
    if len(sys.argv) > 1:   # one-shot for testing: python control_bridge.py status
        args = json.loads(sys.argv[2]) if len(sys.argv) > 2 else {}
        print(json.dumps(COMMANDS[sys.argv[1]](args), default=str, indent=1, ensure_ascii=False))
        return
    pool = ThreadPoolExecutor(max_workers=6)
    emit({"event": "ready", "pid": os.getpid()})
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except ValueError:
            continue
        pool.submit(handle, req)


if __name__ == "__main__":
    main()
