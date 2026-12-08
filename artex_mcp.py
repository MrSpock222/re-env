"""MCP server "artex": lets Claude Code drive a local ARTEX console over its REST API.

ARTEX (github.com/BaaRai/ARTEX) runs its own agents on an LLM profile configured in ARTEX.
This server is the other direction: Claude Code creates and steers tasks, reads findings,
approves or blocks held actions, looks at the recorded traffic and sends requests through
ARTEX, so they are recorded there too. Only for targets you own or may test in writing.

Configuration (environment):
  ARTEX_URL       default http://127.0.0.1:8787
  ARTEX_PASSWORD  the console password; if unset, read from the first line of
                  ARTEX_PASSWORD_FILE (default ~/re-env/artex/.claude-mcp), which
                  `artex.ps1 -ConnectClaude` / `artex.sh --connect-claude` writes.
The console user is always "ARTEX". Uses only the standard library and mcp.
"""

from __future__ import annotations

import ipaddress
import json
import os
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

from mcp.server.fastmcp import FastMCP

URL = os.environ.get("ARTEX_URL", "http://127.0.0.1:8787").rstrip("/")
PASSWORD_FILE = Path(os.environ.get("ARTEX_PASSWORD_FILE", Path.home() / "re-env" / "artex" / ".claude-mcp"))
MAX_CHARS = 60_000   # keeps one tool answer readable for the model

mcp = FastMCP(
    "artex",
    instructions=(
        "ARTEX is a self-hosted penetration-testing console on this machine. Use these tools only "
        "against targets the user owns or is authorized in writing to test; ask when that is unclear. "
        "ARTEX's own agents need an LLM profile in ARTEX (System -> LLM); without one, tasks are "
        "created but do not run, and you do the testing yourself with send_request, which records "
        "each exchange in ARTEX."
    ),
    log_level="WARNING",
)

_token: str | None = None


class ArtexError(Exception):
    pass


def _password() -> str:
    pw = os.environ.get("ARTEX_PASSWORD")
    if pw:
        return pw
    if PASSWORD_FILE.is_file():
        line = PASSWORD_FILE.read_text(encoding="utf-8").splitlines()
        if line and line[0]:
            return line[0]
    raise ArtexError(
        "No ARTEX password configured. Set the console password at http://localhost:8787, then run "
        "`artex.ps1 -ConnectClaude` (Windows) or `bash artex.sh --connect-claude` (macOS) from the "
        "re-env folder and restart Claude Code.")


def _raw(method: str, path: str, body=None, token: str | None = None):
    data = None if body is None else json.dumps(body).encode()
    req = urllib.request.Request(URL + path, data=data, method=method)
    req.add_header("Accept", "application/json")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    if token:
        req.add_header("Authorization", "Bearer " + token)
    try:
        with urllib.request.urlopen(req, timeout=60) as r:
            text = r.read().decode("utf-8", "replace")
            return r.status, text
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "replace")
    except urllib.error.URLError as e:
        raise ArtexError(f"ARTEX is not reachable at {URL} ({e.reason}). Is Docker Desktop running? "
                         "Start ARTEX with artex.ps1 / artex.sh.") from None


def _login() -> str:
    global _token
    status, text = _raw("POST", "/api/auth/login", {"username": "ARTEX", "password": _password()})
    if status != 200:
        raise ArtexError(f"ARTEX login failed (HTTP {status}): {text[:300]}")
    _token = json.loads(text)["token"]
    return _token


def api(method: str, path: str, body=None, query: dict | None = None):
    """Calls the ARTEX API with a session token, logging in again once when it expired."""
    if query:
        q = {k: v for k, v in query.items() if v not in (None, "")}
        if q:
            path += "?" + urllib.parse.urlencode(q)
    token = _token or _login()
    status, text = _raw(method, path, body, token)
    if status == 401:
        status, text = _raw(method, path, body, _login())
    if status >= 400:
        raise ArtexError(f"{method} {path} -> HTTP {status}: {text[:500]}")
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


def _out(value) -> str:
    text = value if isinstance(value, str) else json.dumps(value, indent=1, ensure_ascii=False)
    if len(text) > MAX_CHARS:
        text = text[:MAX_CHARS] + f"\n... ({len(text) - MAX_CHARS} more characters cut; narrow the query)"
    return text


def _scope_kind(value: str) -> str:
    try:
        if "/" in value:
            ipaddress.ip_network(value, strict=False)
            return "cidr"
        ipaddress.ip_address(value)
        return "ip"
    except ValueError:
        return "domain"


@mcp.tool()
def status() -> str:
    """ARTEX health, whether this server can log in, and how many LLM profiles ARTEX has.
    Call this first."""
    code, text = _raw("GET", "/api/health")
    lines = [f"ARTEX at {URL}: health HTTP {code} {text.strip()[:100]}"]
    try:
        profiles = api("GET", "/api/llm/profiles")
        n = len(profiles) if isinstance(profiles, list) else len((profiles or {}).get("profiles", []) or [])
        lines.append("login ok")
        lines.append(f"LLM profiles in ARTEX: {n}" + ("" if n else
                     " (ARTEX's own agents cannot run tasks; you can still use send_request and the data tools)"))
    except ArtexError as e:
        lines.append(str(e))
    return "\n".join(lines)


@mcp.tool()
def list_tasks() -> str:
    """All ARTEX tasks with id, name, status and finding counts."""
    return _out(api("GET", "/api/tasks"))


@mcp.tool()
def get_task(task_id: str) -> str:
    """Details of one task: description, goal, status, progress."""
    return _out(api("GET", f"/api/tasks/{task_id}"))


@mcp.tool()
def create_task(description: str, goal: str, scope: list[str], name: str = "",
                timeout_minutes: int = 0, start_right_away: bool = False) -> str:
    """Creates a task and adds its scope (domains, IPs or CIDRs the agents may touch).

    description: what to test and how (the agents read this); goal: when the task is done;
    scope: e.g. ["app.example.test", "10.0.0.0/24"]; start_right_away: issue a first work item
    without waiting for the planner. Only for targets the user is authorized to test."""
    body = {"description": description, "goal": goal, "name": name,
            "timeout_seconds": max(0, timeout_minutes) * 60}
    if start_right_away:
        body["seed_first_intent"] = True
    task = api("POST", "/api/tasks", body)
    tid = str(task.get("id") or task.get("task", {}).get("id"))
    added = []
    for value in scope:
        value = value.strip()
        if value:
            api("POST", f"/api/tasks/{tid}/scope",
                {"kind": _scope_kind(value), "value": value, "reason": "set by Claude Code"})
            added.append(value)
    return _out({"task_id": tid, "scope": added, "task": task})


@mcp.tool()
def add_scope(task_id: str, value: str, reason: str = "") -> str:
    """Adds a domain, IP or CIDR to a task's scope."""
    return _out(api("POST", f"/api/tasks/{task_id}/scope",
                    {"kind": _scope_kind(value), "value": value, "reason": reason or "set by Claude Code"}))


@mcp.tool()
def control_task(task_id: str, action: str) -> str:
    """Pauses, resumes or completes a task. action: pause | resume | complete (marks the task
    done by hand, e.g. a paused one; every result stays; only when the user asked for it)."""
    if action not in ("pause", "resume", "complete"):
        return "action must be pause, resume or complete"
    return _out(api("POST", f"/api/tasks/{task_id}/control", {"action": action}))


@mcp.tool()
def chat_with_task(task_id: str, message: str) -> str:
    """Sends a message to the task's main agent (needs an LLM profile in ARTEX). The answer
    arrives asynchronously: read it later with get_task or in the ARTEX web chat."""
    return _out(api("POST", "/api/chat", {"message": message}, {"task": task_id}))


@mcp.tool()
def list_findings(task_id: str = "", severity: str = "", status: str = "", search: str = "",
                  limit: int = 50) -> str:
    """Findings, newest first. severity: critical|high|medium|low|info (comma list ok);
    status: e.g. confirmed, unverified, false_positive; search: text in title or details."""
    return _out(api("GET", "/api/exploration/findings",
                    query={"task_id": task_id, "severity": severity, "status": status,
                           "q": search, "page": 1, "limit": max(1, min(limit, 200))}))


@mcp.tool()
def get_finding(finding_id: int) -> str:
    """One finding with its evidence."""
    return _out(api("GET", f"/api/exploration/findings/{finding_id}"))


@mcp.tool()
def update_finding(finding_id: int, status: str = "", severity: str = "", report_state: str = "") -> str:
    """Changes a finding's status, severity or report state (e.g. after you verified it)."""
    body = {k: v for k, v in {"status": status, "severity": severity, "report_state": report_state}.items() if v}
    if not body:
        return "nothing to change"
    return _out(api("PATCH", f"/api/exploration/findings/{finding_id}", body))


@mcp.tool()
def get_report(task_id: str) -> str:
    """The task's report as ARTEX renders it."""
    return _out(api("GET", "/api/report", query={"task": task_id}))


@mcp.tool()
def pending_approvals() -> str:
    """Actions ARTEX holds for a human decision (interception rules, target gate)."""
    return _out(api("GET", "/api/intercept/pending"))


@mcp.tool()
def decide_approval(pending_id: int, allow: bool) -> str:
    """Allows or blocks one held action. Only allow what the user's authorization covers."""
    return _out(api("POST", f"/api/intercept/pending/{pending_id}/decide",
                    {"decision": "allowed" if allow else "denied"}))


@mcp.tool()
def list_traffic(host: str = "", path: str = "", method: str = "", status: str = "",
                 search: str = "", size: int = 50) -> str:
    """HTTP exchanges recorded by ARTEX's proxy, newest first (filters are optional)."""
    return _out(api("GET", "/api/traffic",
                    query={"host": host, "path": path, "method": method, "status": status,
                           "q": search, "page": 0, "size": max(1, min(size, 200))}))


@mcp.tool()
def get_exchange(exchange_id: str) -> str:
    """Full request and response of one recorded exchange."""
    return _out(api("GET", "/api/traffic/exchange", query={"id": exchange_id}))


@mcp.tool()
def send_request(method: str, url: str, headers: dict[str, str] | None = None, body: str = "",
                 apply_rules: bool = False) -> str:
    """Sends one HTTP request from ARTEX and records the exchange in its traffic log.
    apply_rules: run ARTEX's rewrite rules on it. Only to in-scope, authorized targets."""
    hdrs = [{"name": k, "value": v} for k, v in (headers or {}).items()]
    return _out(api("POST", "/api/traffic/replay",
                    {"method": method.upper(), "url": url, "headers": hdrs, "body": body,
                     "apply_rules": apply_rules}))


if __name__ == "__main__":
    mcp.run()
