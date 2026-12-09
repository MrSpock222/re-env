"""Window control inside the re-env tool container (re_gui.py calls it with docker exec).

  ctl.py windows                         JSON list of tool windows (id, name, tool, active)
  ctl.py raise WID                       bring that window to the front (it fills the screen)
  ctl.py open TOOL FILE|- [START END] [--no-raise]
                                         ghidra: front; imhex: open FILE, select START..END;
                                         die: (re)open with FILE
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import time

os.environ.setdefault("DISPLAY", ":1")   # docker exec does not see entry.sh's environment

TOOLS = [
    ("ghidra", re.compile(r"CodeBrowser|^Ghidra\b|Ghidra:", re.I), re.compile(r"ghidra", re.I)),
    ("imhex", re.compile(r"ImHex", re.I), re.compile(r"imhex", re.I)),
    ("die", re.compile(r"Detect It Easy|^DiE\b|^die\b", re.I), re.compile(r"^die\b|detect", re.I)),
]
LOG = "/tmp/re-gui"


def sh(*args: str, timeout: float = 10) -> subprocess.CompletedProcess:
    return subprocess.run(list(args), capture_output=True, text=True, timeout=timeout)


def classify(title: str, cls: str) -> str | None:
    for key, by_title, by_class in TOOLS:
        if by_title.search(title or "") or by_class.search(cls or ""):
            return key
    return None


def rank(w: dict) -> int:
    """Ghidra: the CodeBrowser before the project window, both before dialogs."""
    r = 0
    if re.search(r"CodeBrowser", w["name"], re.I):
        r += 3
    elif re.search(r"^Ghidra\b|Ghidra:", w["name"], re.I):
        r += 1
    return r


def parse_wmctrl(out: str, active: int) -> list[dict]:
    res = []
    for line in out.splitlines():
        p = line.split(None, 4)
        if len(p) < 4:
            continue
        try:
            wid = int(p[0], 16)
        except ValueError:
            continue
        cls, title = p[2], (p[4] if len(p) > 4 else "")
        tool = classify(title, cls)
        if not tool:
            continue
        res.append({"id": f"gui:{wid}", "wid": wid, "name": title or cls, "cls": cls, "tool": tool,
                    "active": wid == active})
    return res


def active_window() -> int:
    a = sh("xdotool", "getactivewindow").stdout.strip()
    return int(a) if a.isdigit() else 0


def windows() -> list[dict]:
    r = sh("wmctrl", "-lx")
    if r.returncode != 0:
        raise RuntimeError(f"wmctrl: {(r.stderr or r.stdout).strip()} (DISPLAY={os.environ.get('DISPLAY')})")
    return parse_wmctrl(r.stdout, active_window())


def best(tool: str) -> dict | None:
    ws = [w for w in windows() if w["tool"] == tool]
    return max(ws, key=rank) if ws else None


def raise_wid(wid: int) -> str:
    sh("wmctrl", "-i", "-a", hex(wid))
    return f"vorn: {hex(wid)}"


def wait_for(tool: str, seconds: float) -> dict | None:
    end = time.time() + seconds
    while time.time() < end:
        w = best(tool)
        if w:
            return w
        time.sleep(0.5)
    return None


def spawn(args: list[str], name: str) -> None:
    os.makedirs(LOG, exist_ok=True)
    with open(f"{LOG}/{name}.log", "ab") as log:
        subprocess.Popen(args, stdout=log, stderr=log, stdin=subprocess.DEVNULL, start_new_session=True)


def die_bin() -> str:
    for b in ("die", "DiE", "detect-it-easy"):
        p = shutil.which(b)
        if p:
            return p
    for p in ("/usr/bin/die", "/opt/die/die", "/usr/lib/die/die"):
        if os.path.isfile(p):
            return p
    raise FileNotFoundError("Detect It Easy fehlt im Container")


def open_tool(tool: str, file: str, select: list[int] | None, do_raise: bool) -> str:
    out = []
    if tool == "imhex":
        had = best("imhex")
        if file:
            # a running ImHex takes the file from a second start (single instance)
            spawn(["imhex", file], "imhex")
            out.append(f"ImHex: {os.path.basename(file)}")
        elif not had:
            spawn(["imhex"], "imhex")
        w = wait_for("imhex", 30)
        if select and w:
            time.sleep(0.5 if had else 2.5)   # a fresh ImHex needs a moment before it takes commands
            sh("imhex", "--select", str(select[0]), str(select[1]), timeout=20)
            out.append(f"Bytes {select[0]:#x}-{select[1]:#x} markiert")
    elif tool == "die":
        if file:
            # DiE has no single instance: close its window(s), then open the newest file
            for w in [x for x in windows() if x["tool"] == "die"]:
                sh("wmctrl", "-i", "-c", hex(w["wid"]))
            time.sleep(0.5)
            spawn([die_bin(), file], "die")
            out.append(f"Detect It Easy: {os.path.basename(file)}")
        elif not best("die"):
            spawn([die_bin()], "die")
        w = wait_for("die", 20)
    else:
        w = wait_for("ghidra", 5)
        if not w:
            return "Ghidra Live startet noch"
    if do_raise and w:
        raise_wid(w["wid"])
    return ", ".join(out) or f"{tool} vorn"


def main() -> None:
    a = sys.argv[1:]
    if not a:
        print(__doc__)
        sys.exit(2)
    if a[0] == "windows":
        print(json.dumps(windows()))
    elif a[0] == "raise" and len(a) == 2:
        print(raise_wid(int(a[1], 0)))
    elif a[0] == "open" and len(a) >= 3:
        no_raise = "--no-raise" in a
        a = [x for x in a if x != "--no-raise"]
        sel = [int(a[3]), int(a[4])] if len(a) >= 5 else None
        print(open_tool(a[1], "" if a[2] == "-" else a[2], sel, not no_raise))
    else:
        print(__doc__)
        sys.exit(2)


if __name__ == "__main__":
    main()
