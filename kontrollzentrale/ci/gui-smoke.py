"""CI: build the tool container (re_gui.py) and check it really works, end to end.

1. build the image and start a container of its own (own name, ports and home folder)
2. the app's page (noVNC kz.html) answers
3. Ghidra Live answers MCP on its port and imports a sample from the mounted home folder
4. ImHex (with a selection) and Detect It Easy open through re_gui.show, like the hooks
5. screenshots of the screen with each tool in front (test-results/gui-*.png)

  python ci/gui-smoke.py            (needs Docker; Node + Playwright for the screenshots)
"""
from __future__ import annotations

import json
import re
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
OUT = HERE.parent / "test-results"
OUT.mkdir(exist_ok=True)


def free_port() -> int:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


REAL_HOME = str(Path.home())   # Playwright's browsers live there
TMP = Path(tempfile.mkdtemp(prefix="kz-gui-ci-"))
HOME = TMP / "home"
(HOME / "samples").mkdir(parents=True)
os.environ.setdefault("DOCKER_CONFIG", str(Path.home() / ".docker"))
os.environ.update(HOME=str(HOME), RE_ENV_HOME=str(HOME / "re-env"),
                  RE_GUI_NAME=f"re-env-gui-ci-{os.environ.get('GITHUB_RUN_ID', os.getpid())}",
                  RE_GUI_PORT=str(free_port()), RE_GUI_MCP_PORT=str(free_port()))
(HOME / "re-env").mkdir()
sys.path.insert(0, str(REPO))
import re_gui  # noqa: E402

MCP = f"http://127.0.0.1:{re_gui.MCP_PORT}/mcp"
SAMPLE = HOME / "samples" / "sample-ls"
shutil.copy("/bin/ls", SAMPLE)   # not copy2: macOS system flags on /bin/ls may not be copied


def step(msg: str) -> None:
    print(f"\n== {msg}", flush=True)


def wait(what: str, fn, seconds: float, every: float = 2):
    end = time.time() + seconds
    last = None
    while time.time() < end:
        try:
            r = fn()
            if r:
                return r
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(every)
    raise TimeoutError(f"{what}: nicht innerhalb von {seconds:.0f} s ({last})")


def http_ok(url: str) -> bool:
    with urllib.request.urlopen(url, timeout=5) as r:
        return r.status == 200


class Mcp:
    """Minimal MCP client over streamable HTTP (JSON or SSE answers)."""

    def __init__(self, url: str):
        self.url, self.sid, self.n = url, None, 0

    def _post(self, body: dict) -> dict | None:
        req = urllib.request.Request(self.url, data=json.dumps(body).encode(), method="POST",
                                     headers={"Content-Type": "application/json",
                                              "Accept": "application/json, text/event-stream",
                                              **({"mcp-session-id": self.sid} if self.sid else {})})
        with urllib.request.urlopen(req, timeout=120) as r:
            self.sid = r.headers.get("mcp-session-id") or self.sid
            raw = r.read().decode("utf-8", "replace")
        if not raw.strip():
            return None
        if raw.lstrip().startswith("{"):
            return json.loads(raw)
        msgs = [json.loads(ln[5:]) for ln in raw.splitlines() if ln.startswith("data:") and ln[5:].strip()]
        return next((m for m in msgs if "id" in m), msgs[-1] if msgs else None)

    def call(self, method: str, params: dict | None = None) -> dict:
        self.n += 1
        r = self._post({"jsonrpc": "2.0", "id": self.n, "method": method, "params": params or {}})
        if not r or "error" in r:
            raise RuntimeError(f"{method}: {r}")
        return r["result"]

    def init(self) -> bool:
        self.call("initialize", {"protocolVersion": "2025-06-18", "capabilities": {},
                                 "clientInfo": {"name": "kz-gui-smoke", "version": "1"}})
        self._post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return True

    def tool(self, name: str, args: dict) -> str:
        r = self.call("tools/call", {"name": name, "arguments": args})
        return "\n".join(c.get("text", "") for c in r.get("content", []))


def shot(name: str, size: str = "", action: str = "") -> dict:
    js = HERE / "gui-shot.js"
    extra = [size or "1400x860"] + ([action] if action else [])
    r = subprocess.run(["node", str(js), re_gui.URL, str(OUT / f"gui-{name}.png"), *extra],
                       cwd=HERE.parent, capture_output=True, text=True, timeout=120,
                       env={**os.environ, "HOME": REAL_HOME})
    out = (r.stdout or r.stderr).strip()
    print(f"screenshot {name}: {out[-300:]}")
    m = re.search(r"(\{.*\})\s*$", out)
    return json.loads(m.group(1)) if m else {}


def tool_window(tool: str):
    ws = re_gui.windows()
    print("  windows:", [(w["tool"], w["name"]) for w in ws], flush=True)
    return next((w for w in ws if w["tool"] == tool), None)


def main() -> int:
    ok = False
    try:
        step("build and start")
        print(re_gui.start(log=print))
        step("page for the app")
        wait("kz.html", lambda: http_ok(re_gui.URL), 60)
        wait("noVNC core", lambda: http_ok(re_gui.URL.replace("kz.html", "core/rfb.js")), 10)
        print("ok", re_gui.URL)
        print(subprocess.run(["docker", "exec", re_gui.NAME, "glxinfo", "-B"], capture_output=True, text=True).stdout[:600])

        step("Ghidra Live answers MCP")
        m = Mcp(MCP)
        wait("MCP initialize", m.init, 300, 5)
        tools = [t["name"] for t in m.call("tools/list")["tools"]]
        print(len(tools), "tools:", ", ".join(sorted(tools))[:300])
        assert "import_binary" in tools, tools
        print(m.tool("import_binary", {"binary_path": str(SAMPLE)})[:300])
        wait("sample in the project", lambda: "sample-ls" in m.tool("list_project_binaries", {}), 300, 5)
        print("imported:", m.tool("list_project_binaries", {})[:300])
        w = wait("Ghidra window", lambda: tool_window("ghidra"), 120)
        print("window:", w["name"])
        print(re_gui.show("ghidra"))
        time.sleep(3)
        shot("ghidra")

        step("ImHex with a selection, like an agent's hexdump")
        print(re_gui.show("imhex", str(SAMPLE), select=[0, 63]))
        w = wait("ImHex window", lambda: tool_window("imhex"), 90)
        print("window:", w["name"])
        time.sleep(3)
        shot("imhex")

        step("Detect It Easy")
        print(re_gui.show("die", str(SAMPLE)))
        w = wait("DiE window", lambda: tool_window("die"), 90)
        print("window:", w["name"])
        time.sleep(3)
        shot("die")

        step("small monitor: the screen keeps a minimum size and is scaled down, not cut off")
        sz = shot("die-small", "560x340")
        print(sz)
        assert sz, "no sizes from the page"
        assert sz["fb"][0] >= 1280 and sz["fb"][1] >= 800, f"remote screen too small: {sz}"
        assert sz["shown"][0] <= sz["page"][0] + 1 and sz["shown"][1] <= sz["page"][1] + 1, f"picture cut off: {sz}"
        print(re_gui.show("die"))

        step("clicks reach the tools through the page (not only the mouse moves)")
        subprocess.run(["docker", "exec", "-d", re_gui.NAME, "sh", "-c", "xev -event button > /tmp/xev.log 2>&1"])
        time.sleep(2)   # xev's window comes up maximized in front
        shot("clicks", "800x500", "click")
        log = subprocess.run(["docker", "exec", re_gui.NAME, "cat", "/tmp/xev.log"], capture_output=True, text=True).stdout
        subprocess.run(["docker", "exec", re_gui.NAME, "pkill", "-x", "xev"])
        presses, releases = log.count("ButtonPress"), log.count("ButtonRelease")
        print(f"clicks: {presses} presses, {releases} releases")
        assert presses >= 3 and releases >= 3, "clicks from the page do not reach the window:\n" + log[-800:]

        step("pin: the person's choice stays in front")
        re_gui.pin("die")
        print(re_gui.show("ghidra", auto=True))
        time.sleep(1)
        active = next((x for x in re_gui.windows() if x["active"]), None)
        print("in front:", active and active["name"])
        assert active and active["tool"] == "die", active
        re_gui.pin("off")
        print(json.dumps(re_gui.windows(), indent=1))
        ok = True
    except Exception:  # noqa: BLE001
        traceback.print_exc()
    finally:
        step("container logs")
        print(subprocess.run(["docker", "logs", "--tail", "60", re_gui.NAME], capture_output=True, text=True).stdout[-4000:])
        r = subprocess.run(["docker", "exec", re_gui.NAME, "bash", "-c", "tail -n 40 /tmp/re-gui/*.log"],
                           capture_output=True, text=True)
        print(r.stdout[-8000:])
        re_gui.stop()
        subprocess.run(["docker", "volume", "rm", "-f", re_gui.HOME_VOLUME], capture_output=True)
        shutil.rmtree(TMP, ignore_errors=True)
    print("\nRESULT:", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
