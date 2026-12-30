"""The re-env tool container: Ghidra Live, ImHex and Detect It Easy in a Linux container,
shown and operated inside the Kontrollzentrale (no external windows, no screen capture).

The container runs a virtual screen (TigerVNC) with the tools on it and serves it to the
app as a web page (noVNC, http://127.0.0.1:6080/kz.html): the Kontrollzentrale draws that
screen in its tool monitor, and mouse and keyboard go straight to the tools. The screen
takes the size of the monitor, every tool window fills it, and the monitor switches
between them.

Ghidra Live inside the container is the same pyghidra-mcp GUI server as on the host
(streamable HTTP on 127.0.0.1:8765, MCP server "ghidra-live"), so Claude, the ARTEX
agents and ghidra_follow.py work with it unchanged: what the agents do appears in the
same Ghidra you see. workspace.py hands ImHex / Detect It Easy / Ghidra to the container
while it runs (agents' hexdumps select the bytes in ImHex, as before).

Files: the home folder is mounted read-only at the same path (macOS/Linux), drives at
/host/<letter> on Windows (pyghidra-mcp's import_binary translates C:\\... paths). Files
outside are copied into ~/re-env/gui-share first. The tools never write to your files.

  python re_gui.py pull                  fetch the finished image from GitHub (ghcr.io, private;
                                         the server builds it after every merge), a few minutes
  python re_gui.py build [--pull]        build the image here instead (re-env-gui), 10 to 20 minutes
  python re_gui.py push                  CI: upload the built image to ghcr.io
  python re_gui.py start                 fetch or build if needed, then start (stops nothing else)
  python re_gui.py stop
  python re_gui.py status                JSON: running, url, mcp
  python re_gui.py host-check [--ask]    for the desktop launcher "Ghidra Live (Claude)": exit 3
                                         and a German note when Ghidra Live already runs (in
                                         this container or on port 8765), else 0; --ask offers
                                         to open the container's screen in the browser
  python re_gui.py windows               JSON: the tool windows in the container
  python re_gui.py show TOOL [FILE] [--select START END] [--auto]
                                         TOOL: ghidra, imhex, die
  python re_gui.py raise ID              ID from `windows` (gui:<number>)
  python re_gui.py pin [TOOL|off]        the app's manual choice: --auto calls of the
                                         hooks open files but do not switch away from it
"""
from __future__ import annotations

import hashlib
import json
import os
import platform
import posixpath
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
WIN = sys.platform == "win32"
NAME = os.environ.get("RE_GUI_NAME", "re-env-gui")   # tests run their own next to yours
IMAGE = "re-env-gui:latest"
# finished images, built by the server (CI job "Tool container") and tagged with wanted()
# (context_hash(), "-arm64" for the ARM image)
REGISTRY = os.environ.get("RE_GUI_REGISTRY", "ghcr.io/mrspock222/re-env-gui")
SOURCE_REPO = "https://github.com/MrSpock222/re-env"
HOME_VOLUME = NAME + "-home"             # tool settings (Ghidra, ImHex) survive restarts
VNC_PORT = int(os.environ.get("RE_GUI_PORT", "6080"))
MCP_PORT = int(os.environ.get("RE_GUI_MCP_PORT", "8765"))
URL = f"http://127.0.0.1:{VNC_PORT}/kz.html"
PIN = ROOT / "gui-pin"
MARK = ROOT / "gui-container.json"       # written on start, removed on stop: cheap "is it on"
SHARE = ROOT / "gui-share"               # copies of files from outside the mounted folders
TOOLS = ("ghidra", "imhex", "die")
CONTEXT_FILES = ["Dockerfile", "install_pkg.sh", "entry.sh", "ctl.py", "openbox-rc.xml",
                 "kz.html", "patch_pyghidra_paths.py"]
# release assets per CPU, alternatives in order (see gui-container/fetch_release.py)
ASSETS = {
    "amd64": {
        "IMHEX_URL": ("WerWolv/ImHex", "latest", r"Ubuntu-24\.04-x86_64\.deb$ || x86_64\.AppImage$"),
        "DIE_URL": ("horsicq/DIE-engine", "latest",
                    r"[Uu]buntu[_-]24\.04.*amd64\.deb$ || [Dd]ebian[_-]12.*amd64\.deb$ || x86_64\.AppImage$"),
    },
    # Apple Silicon (and ARM Linux): native, no emulation. ImHex has no arm64 .deb, its AppImage
    # is unpacked like the x86_64 one; DIE has an Ubuntu 24.04 (noble) arm64 package.
    "arm64": {
        "IMHEX_URL": ("WerWolv/ImHex", "latest",
                      r"Ubuntu-24\.04-(aarch64|arm64)\.deb$ || (aarch64|arm64)\.AppImage$"),
        "DIE_URL": ("horsicq/DIE-engine", "latest",
                    r"noble_arm64\.deb$ || [Uu]buntu[_-]24\.04.*arm64\.deb$ || (aarch64|arm64)\.AppImage$"),
    },
}


_ARCH = ""


def arch() -> str:
    """CPU of the Docker engine: "arm64" (Apple Silicon, ARM Linux) or "amd64". The image is
    built for it, so Docker Desktop on a Mac runs it natively instead of emulating x86_64.
    RE_GUI_ARCH overrides (tests, or a deliberate amd64 image on ARM)."""
    global _ARCH
    if os.environ.get("RE_GUI_ARCH"):
        return "arm64" if os.environ["RE_GUI_ARCH"] in ("arm64", "aarch64") else "amd64"
    if not _ARCH:
        m = ""
        try:
            m = _run(["docker", "info", "--format", "{{.Architecture}}"], timeout=20).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            pass
        m = (m or platform.machine()).lower()
        _ARCH = "arm64" if m in ("arm64", "aarch64") else "amd64"
    return _ARCH


def docker_platform() -> str:
    return "linux/" + arch()


def wanted() -> str:
    """re-env.hash label (and ghcr.io tag) the image needs: the source hash, plus "-arm64" for
    the ARM image, so an image of the other CPU counts as outdated and is replaced."""
    return context_hash() + ("-arm64" if arch() == "arm64" else "")


def _say(msg: str) -> None:
    print(f"[re-gui] {msg}", file=sys.stderr, flush=True)


def _run(args: list[str], timeout: float = 30, **kw) -> subprocess.CompletedProcess:
    if WIN:
        kw.setdefault("creationflags", subprocess.CREATE_NO_WINDOW)
    return subprocess.run(args, capture_output=True, text=True, timeout=timeout, encoding="utf-8",
                          errors="replace", **kw)


def _source_dir() -> Path:
    """gui-container/ next to this file (repo or ~/re-env)."""
    for d in (HERE / "gui-container", ROOT / "gui-container"):
        if (d / "Dockerfile").is_file():
            return d
    raise FileNotFoundError("gui-container/Dockerfile fehlt: re-env-Installer ausführen")


def _requirements() -> str:
    """pyghidra-mcp and mcp pinned like the host (requirements.txt)."""
    for f in (HERE / "requirements.txt", ROOT / "requirements.txt"):
        if f.is_file():
            keep = [ln.split("#")[0].strip() for ln in f.read_text(encoding="utf-8").splitlines()
                    if re.match(r"\s*(pyghidra-mcp|mcp)\b", ln)]
            if keep:
                return "\n".join(keep) + "\n"
    return "pyghidra-mcp==0.3.0\nmcp[cli]==1.30.0\n"


def _patch_gui() -> Path:
    for f in (HERE / "patch_pyghidra_gui.py", ROOT / "patch_pyghidra_gui.py"):
        if f.is_file():
            return f
    raise FileNotFoundError("patch_pyghidra_gui.py fehlt")


def context_hash() -> str:
    """What the image is built from: a changed file means a new build."""
    h = hashlib.sha256()
    src = _source_dir()
    lf = lambda b: b.replace(b"\r\n", b"\n")   # same hash for a Windows checkout (CRLF)
    for n in CONTEXT_FILES:
        h.update(n.encode() + b"\0" + lf((src / n).read_bytes()))
    h.update(_requirements().encode())
    h.update(lf(_patch_gui().read_bytes()))
    return h.hexdigest()[:16]


def image_hash() -> str:
    r = _run(["docker", "image", "inspect", IMAGE, "--format", '{{index .Config.Labels "re-env.hash"}}'])
    return r.stdout.strip() if r.returncode == 0 else ""


def _dockerfile_arg(name: str) -> str:
    m = re.search(rf"^ARG {name}=(\S+)", (_source_dir() / "Dockerfile").read_text(encoding="utf-8"), re.M)
    return m.group(1) if m else ""


def build_args(log=print) -> dict:
    """Download URLs of Ghidra (the installers' version), ImHex and DIE (newest release)."""
    sys.path.insert(0, str(_source_dir()))
    import fetch_release as fr
    out = {}
    _tag, name, out["GHIDRA_URL"] = fr.find_asset("NationalSecurityAgency/ghidra", _dockerfile_arg("GHIDRA_TAG"), r"_PUBLIC_.*\.zip$")
    log(f"Ghidra: {name}")
    out["ARCH"] = arch()
    for key, (repo, tag, rx) in ASSETS[arch()].items():
        tag, name, out[key] = fr.find_asset(repo, tag, rx)
        log(f"{repo.split('/')[1]} {tag}: {name}")
    return out


def build(pull: bool = False, log=print) -> str:
    """docker build in a small temporary context (only the files the image needs)."""
    want = wanted()
    urls = build_args(log)
    with tempfile.TemporaryDirectory(prefix="re-gui-") as tmp:
        t = Path(tmp)
        src = _source_dir()
        for n in CONTEXT_FILES:
            shutil.copy2(src / n, t / n)
        shutil.copy2(_patch_gui(), t / "patch_pyghidra_gui.py")
        (t / "requirements-gui.txt").write_text(_requirements(), encoding="utf-8")
        args = ["docker", "build", "--platform", docker_platform(), "-t", IMAGE, "--label", f"re-env.hash={want}",
                "--label", f"org.opencontainers.image.source={SOURCE_REPO}"]
        for k, v in urls.items():
            args += ["--build-arg", f"{k}={v}"]
        if pull:
            args.append("--pull")
        args.append(str(t))
        log("$ docker build --platform " + docker_platform() + " -t " + IMAGE + " (Ghidra, ImHex, DIE)")
        p = subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                             encoding="utf-8", errors="replace",
                             **({"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {}))
        for line in p.stdout:
            log(line.rstrip())
        if p.wait() != 0:
            raise RuntimeError(f"docker build fehlgeschlagen (Code {p.returncode})")
    return want


# ------------------------------------------------------------------ finished image from GitHub
def _registry_host() -> str:
    return REGISTRY.split("/", 1)[0]


def _gh_login(log=print) -> bool:
    """docker login to ghcr.io with the GitHub CLI's token (needs the read:packages scope)."""
    gh = shutil.which("gh")
    if not gh:
        return False
    tok = _run([gh, "auth", "token"], timeout=20).stdout.strip()
    user = _run([gh, "api", "user", "--jq", ".login"], timeout=20).stdout.strip()
    if not tok or not user:
        return False
    r = _run(["docker", "login", _registry_host(), "-u", user, "--password-stdin"], timeout=60, input=tok)
    if r.returncode != 0:
        log("docker login " + _registry_host() + ": " + (r.stderr or r.stdout).strip()[-200:])
    return r.returncode == 0


def pull(log=print) -> bool:
    """Fetch the image the server built for exactly these files. False: not there (yet), or
    no access; then start() builds here."""
    want = wanted()
    ref = f"{REGISTRY}:{want}"
    log("Lade das fertige Image vom Server (GitHub, rund 2 GB)")
    log(f"$ docker pull {ref}")
    for attempt in (1, 2):
        p = subprocess.Popen(["docker", "pull", "--platform", docker_platform(), ref], stdout=subprocess.PIPE,
                             stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                             **({"creationflags": subprocess.CREATE_NO_WINDOW} if WIN else {}))
        out = []
        for line in p.stdout:
            out.append(line.rstrip())
            if "Pull complete" in line or "Digest:" in line or "Status:" in line:
                log(line.rstrip())
        if p.wait() == 0:
            break
        text = "\n".join(out[-5:])
        denied = re.search(r"denied|unauthorized|authentication required|forbidden", text, re.I)
        if attempt == 1 and denied and _gh_login(log):
            continue
        if denied:
            log("Kein Zugriff auf " + REGISTRY + ". Einmalig ausführen: gh auth refresh -h github.com -s read:packages")
        else:
            log("Fertiges Image nicht gefunden (" + (out[-1] if out else "?") + ")")
        return False
    _run(["docker", "tag", ref, IMAGE], timeout=60)
    if image_hash() != want:
        log("Geladenes Image passt nicht zu diesen Dateien")
        return False
    return True


def push(log=print) -> str:
    """CI: upload the image built for these files (docker login to ghcr.io done before)."""
    want = wanted()
    if image_hash() != want:
        raise RuntimeError("re-env-gui ist nicht für diese Dateien gebaut: erst build")
    for tag in (want, "latest" if arch() == "amd64" else "latest-" + arch()):
        ref = f"{REGISTRY}:{tag}"
        for cmd in (["docker", "tag", IMAGE, ref], ["docker", "push", ref]):
            r = _run(cmd, timeout=1800)
            if r.returncode != 0:
                raise RuntimeError(" ".join(cmd[:2]) + ": " + (r.stderr or r.stdout).strip()[-400:])
        log("hochgeladen: " + ref)
    return f"{REGISTRY}:{want}"


# ------------------------------------------------------------------ paths and mounts
def _drives() -> list[str]:
    """Windows: fixed drives that exist (C, D, J, ...)."""
    out = []
    for c in "CDEFGHIJKLMNOPQRSTUVWXYZ":
        if Path(f"{c}:\\").exists():
            out.append(c)
    return out


def live_project_host() -> Path:
    return ROOT / "ghidra-live-container"


def live_project_container() -> str:
    return "/re-gui/ghidra-live" if WIN else str(live_project_host())


def to_container(path: str, win: bool = WIN, home: str | None = None) -> str | None:
    """Where the container sees a host file, or None when it is not mounted."""
    if not path:
        return None
    if win:
        m = re.match(r"^([A-Za-z]):[\\/](.*)$", path)
        if not m:
            return None
        return f"/host/{m.group(1).lower()}/" + m.group(2).replace("\\", "/")
    home = home or str(Path.home())
    p = posixpath.abspath(path)   # a POSIX host (also when tested on Windows)
    return p if p == home or p.startswith(home.rstrip("/") + "/") else None


def mounts(win: bool = WIN, home: str | None = None, drives: list[str] | None = None) -> list[str]:
    args = ["-v", f"{HOME_VOLUME}:/home/re"]
    share = str(SHARE)
    if win:
        for d in (drives if drives is not None else _drives()):
            args += ["-v", f"{d}:\\:/host/{d.lower()}:ro"]
        args += ["-v", f"{live_project_host()}:{live_project_container()}",
                 "-v", f"{share}:/re-gui/share:ro", "-e", "RE_GUI_PATHMAP=windows"]
    else:
        home = home or str(Path.home())
        args += ["-v", f"{home}:{home}:ro", "-v", f"{live_project_host()}:{live_project_host()}",
                 "-e", f"RE_GUI_HOSTHOME={home}"]
    return args


def run_args(win: bool = WIN, home: str | None = None, drives: list[str] | None = None,
             uid: str | None = None) -> list[str]:
    args = ["docker", "run", "-d", "--name", NAME, "--platform", docker_platform(), "--restart", "unless-stopped",
            "--shm-size", "512m", "--cap-drop", "ALL", "--security-opt", "no-new-privileges",
            "-p", f"127.0.0.1:{VNC_PORT}:6080", "-p", f"127.0.0.1:{MCP_PORT}:8765",
            "-e", f"GHIDRA_LIVE={live_project_container()}"]
    if not win:
        uid = uid or f"{os.getuid()}:{os.getgid()}"
        args += ["--user", uid]
    return args + mounts(win, home, drives) + [IMAGE]


def _container_file(path: str) -> str:
    """The path of FILE inside the container; files outside the mounts are copied in."""
    if not path:
        return ""
    inside = to_container(path)
    if inside:
        return inside
    src = Path(path)
    SHARE.mkdir(parents=True, exist_ok=True)
    dst = SHARE / f"{hashlib.sha256(str(src).encode()).hexdigest()[:8]}-{src.name}"
    shutil.copy2(src, dst)
    return to_container(str(dst)) or (f"/re-gui/share/{dst.name}" if WIN else str(dst))


# ------------------------------------------------------------------ lifecycle
def _port_open(port: int) -> bool:
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=0.5):
            return True
    except OSError:
        return False


def state() -> str:
    r = _run(["docker", "inspect", NAME, "--format", "{{.State.Status}}"], timeout=15)
    return r.stdout.strip() if r.returncode == 0 else "missing"


def container_hash() -> str:
    """re-env.hash of the image the container runs (it keeps running an old one after a pull)."""
    r = _run(["docker", "inspect", NAME, "--format", '{{index .Config.Labels "re-env.hash"}}'], timeout=15)
    return r.stdout.strip() if r.returncode == 0 else ""


def running() -> bool:
    """Cheap check for the hooks: the start mark and the web port."""
    return MARK.is_file() and _port_open(VNC_PORT)


def status() -> dict:
    st = state()
    return {"state": st, "running": st == "running" and _port_open(VNC_PORT), "url": URL,
            "mcp": _port_open(MCP_PORT), "image": bool(image_hash()),
            "outdated": image_hash() not in ("", wanted())
            or (st == "running" and container_hash() not in ("", wanted()))}


def start(log=print) -> str:
    st = state()
    if st == "running" and container_hash() == wanted():
        MARK.write_text(json.dumps({"url": URL, "t": time.time()}), encoding="utf-8")
        return "läuft schon"
    if st != "missing":   # stopped, or running an older image
        r = _run(["docker", "rm", "-f", NAME], timeout=90)
        if r.returncode != 0 and state() != "missing":
            raise RuntimeError("Der alte Tool-Container lässt sich nicht beenden (" + (r.stderr or r.stdout).strip()[-200:]
                               + "). Docker Desktop neu starten, dann erneut versuchen.")
    if image_hash() != wanted():
        if os.environ.get("RE_GUI_NO_PULL") or not pull(log):
            log("Baue re-env-gui hier (einmalig 10 bis 20 Minuten)")
            build(log=log)
    for port, what in ((MCP_PORT, "Ghidra Live (MCP)"), (VNC_PORT, "Tool-Ansicht")):
        if _port_open(port):
            raise RuntimeError(f"Port {port} ist belegt ({what}): läuft Ghidra Live noch auf dem Rechner? Erst beenden.")
    live_project_host().mkdir(parents=True, exist_ok=True)
    SHARE.mkdir(parents=True, exist_ok=True)
    r = _run(run_args(), timeout=120)
    if r.returncode != 0:
        raise RuntimeError("docker run: " + (r.stderr or r.stdout).strip()[-400:])
    for _ in range(60):
        if _port_open(VNC_PORT):
            break
        time.sleep(1)
    MARK.write_text(json.dumps({"url": URL, "t": time.time()}), encoding="utf-8")
    return "gestartet: " + URL


HOST_PORT = 8765     # the desktop launcher "Ghidra Live (Claude)" always serves here
BUSY = 3             # host-check: do not start Ghidra Live on the host


def host_check(ask: bool = False) -> int:
    """For the desktop launcher "Ghidra Live (Claude)" (Ghidra Live on the host), before it
    starts pyghidra-mcp on port 8765: 0 = go ahead; BUSY = Ghidra Live already runs, in the
    tool container (which also holds the Live project) or in another host window, and the
    launcher would only die with "address already in use". Prints why, in German. ask:
    offer to open the container's screen in the browser (only in a terminal)."""
    try:
        sys.stdout.reconfigure(errors="replace")   # Windows console code pages
    except (AttributeError, ValueError):
        pass
    busy = _port_open(HOST_PORT)
    if not busy and not MARK.is_file():
        return 0
    try:
        in_container = state() == "running"
    except (OSError, subprocess.SubprocessError):   # no docker CLI, Docker Desktop hangs
        in_container = False
    stop_cmd = f'"{sys.executable}" "{Path(__file__).resolve()}" stop'
    if in_container:
        print("Ghidra Live läuft schon im Tool-Container (re-env-gui) und belegt Port "
              f"{HOST_PORT}.\nClaude und die ARTEX-Agenten arbeiten mit diesem Ghidra; ein zweites "
              "auf dem Rechner\nwürde nur mit \"Port belegt\" abstürzen. Deshalb startet hier nichts.\n\n"
              "  Ansehen und bedienen: in der Kontrollzentrale (Tool-Monitor)\n"
              f"  oder im Browser: {URL}\n\n"
              "  Lieber das Ghidra-Fenster direkt auf dem Rechner? Erst den Tool-Container beenden:\n"
              f"    {stop_cmd}\n"
              "  dann diesen Starter erneut öffnen.")
        if ask and sys.stdin and sys.stdin.isatty():
            try:
                yes = input("\nTool-Ansicht jetzt im Browser öffnen? [j/N] ").strip().lower() in ("j", "ja", "y", "yes")
            except EOFError:
                yes = False
            if yes:
                import webbrowser  # noqa: PLC0415
                webbrowser.open(URL)
        return BUSY
    if busy:
        find = (f"netstat -ano | findstr :{HOST_PORT}" if WIN
                else f"lsof -nP -iTCP:{HOST_PORT} -sTCP:LISTEN")
        print(f"Port {HOST_PORT} ist schon belegt: Ghidra Live läuft vermutlich bereits auf diesem Rechner\n"
              "(ein anderes Fenster \"Ghidra Live (Claude)\"). Claude nutzt das laufende; ein zweites\n"
              "würde nur mit \"Port belegt\" abstürzen. Deshalb startet hier nichts.\n\n"
              f"  Wer den Port belegt: {find}")
        return BUSY
    return 0   # only a stale start mark of the container


def stop() -> str:
    MARK.unlink(missing_ok=True)
    r = _run(["docker", "rm", "-f", NAME], timeout=60)
    return "gestoppt" if r.returncode == 0 else "lief nicht"


# ------------------------------------------------------------------ windows
def _ctl(*args: str, timeout: float = 30) -> str:
    r = _run(["docker", "exec", NAME, "python3", "/opt/re-gui/ctl.py", *args], timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError((r.stderr or r.stdout).strip()[-300:] or f"ctl {args[0]} fehlgeschlagen")
    return r.stdout.strip()


def windows() -> list[dict]:
    return json.loads(_ctl("windows", timeout=10) or "[]")


def raise_window(wid: str) -> str:
    return _ctl("raise", str(wid).removeprefix("gui:"))


def pinned() -> str:
    try:
        return PIN.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def pin(tool: str) -> str:
    if tool in ("", "off", "none", None):
        PIN.unlink(missing_ok=True)
        return "automatisch"
    PIN.write_text(tool, encoding="utf-8")
    return tool


def show(tool: str, file: str = "", select: list[int] | None = None, auto: bool = False) -> str:
    tool = tool.lower()
    if tool not in TOOLS:
        return f"{tool}: nicht im Tool-Container"
    args = ["open", tool, _container_file(file) if file else "-"]
    if select:
        args += [str(int(select[0])), str(int(select[1]))]
    p = pinned()
    if auto and p and p != tool:
        args.append("--no-raise")   # the person chose another tool in the app: open, do not switch
    return _ctl(*args, timeout=90)


def main() -> None:
    a = sys.argv[1:]
    auto = "--auto" in a
    a = [x for x in a if x != "--auto"]
    select = None
    if "--select" in a:
        i = a.index("--select")
        select = [int(a[i + 1], 0), int(a[i + 2], 0)]
        del a[i:i + 3]
    if not a or a[0] in ("-h", "--help"):
        print(__doc__)
        return
    c = a[0]
    try:
        if c == "build":
            print(build(pull="--pull" in a))
        elif c == "pull":
            sys.exit(0 if pull() else 1)
        elif c == "push":
            print(push())
        elif c == "start":
            print(start())
        elif c == "stop":
            print(stop())
        elif c == "status":
            print(json.dumps(status()))
        elif c == "host-check":
            sys.exit(host_check(ask="--ask" in a))
        elif c == "windows":
            print(json.dumps(windows()))
        elif c == "show" and len(a) >= 2:
            print(show(a[1], a[2] if len(a) > 2 else "", select, auto))
        elif c == "raise" and len(a) == 2:
            print(raise_window(a[1]))
        elif c == "pin":
            print(pin(a[1] if len(a) > 1 else "off"))
        elif c == "run-args":   # for tests and debugging
            print(json.dumps(run_args()))
        else:
            print(__doc__)
            sys.exit(2)
    except Exception as e:  # noqa: BLE001
        print(f"re-gui: {e}", file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
