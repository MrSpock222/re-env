"""Fixes the start of Ghidra Live (pyghidra-mcp --gui) in the installed pyghidra-mcp.

pyghidra-mcp opens the project itself about three seconds after Ghidra starts. Ghidra is
then still restoring the same project (its last opened one), so one of the two finds it
locked: Ghidra shows "Project is Locked" and the GUI stays without an active project.
The patch lets Ghidra restore the project first (pyghidra-mcp waits 30 s before opening it
itself) and makes a project that pyghidra-mcp does open the active one in the GUI.

Idempotent; run by the re-env installers after every package install. Prints what it did.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MARK = "# re-env:"
EDITS = [
    (
        "            if front_end_tool is not None and not attempted_open:",
        "            # re-env: give Ghidra time to restore its last project itself; opening it here at\n"
        "            # the same moment locks it and leaves the GUI without an active project.\n"
        "            if front_end_tool is not None and not attempted_open and time.time() > deadline - timeout + 30:",
    ),
    (
        "        opened_project = project_manager.createProject(locator, None, True)\n    return opened_project",
        "        opened_project = project_manager.createProject(locator, None, True)\n"
        "    if opened_project is not None and AppInfo.getActiveProject() is None:\n"
        "        front_end_tool.setActiveProject(opened_project)  # re-env: show it in the GUI\n"
        "    return opened_project",
    ),
]


def main() -> int:
    spec = importlib.util.find_spec("pyghidra_mcp")
    if not spec or not spec.submodule_search_locations:
        print("pyghidra-mcp is not installed; nothing to patch")
        return 0
    path = Path(list(spec.submodule_search_locations)[0]) / "gui_context.py"
    if not path.is_file():
        print(f"{path} not found; pyghidra-mcp changed, patch not needed or not possible")
        return 0
    src = path.read_text(encoding="utf-8")
    nl = "\r\n" if "\r\n" in src else "\n"
    s = src.replace("\r\n", "\n")
    done = 0
    for old, new in EDITS:
        if new in s:
            continue
        if old not in s:
            print("pyghidra-mcp GUI patch: code changed upstream, left as it is (check Ghidra Live)")
            return 0
        s = s.replace(old, new)
        done += 1
    if done:
        path.write_text(s.replace("\n", nl), encoding="utf-8", newline="")
        print(f"pyghidra-mcp GUI patch applied ({done} edits)")
    else:
        print("pyghidra-mcp GUI patch already in place")
    return 0


if __name__ == "__main__":
    sys.exit(main())
