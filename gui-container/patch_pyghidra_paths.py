"""Lets Ghidra Live in the re-env tool container import files by their Windows path.

On Windows the agents name files as C:\\Users\\...\\sample.exe; the container sees drive C
at /host/c (re_gui.py mounts every drive read-only there). With RE_GUI_PATHMAP=windows,
import_binary translates such a path before pyghidra-mcp looks at it. macOS and Linux
mount the home folder at the same path, so nothing changes there.

Idempotent; run once while the image is built. Prints what it did.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

MARK = "# re-env: windows paths"
OLD = ('    pyghidra_context = _get_pyghidra_context(ctx)\n'
       '    return pyghidra_context.import_binary_backgrounded(binary_path)\n')
NEW = ('    pyghidra_context = _get_pyghidra_context(ctx)\n'
       f'    {MARK}\n'
       '    import os as _os, re as _re\n'
       '    _m = _re.match(r"^([A-Za-z]):[\\\\/](.*)$", binary_path or "")\n'
       '    if _m and _os.environ.get("RE_GUI_PATHMAP") == "windows":\n'
       '        binary_path = f"/host/{_m.group(1).lower()}/" + _m.group(2).replace("\\\\", "/")\n'
       '    return pyghidra_context.import_binary_backgrounded(binary_path)\n')


def main() -> int:
    spec = importlib.util.find_spec("pyghidra_mcp")
    if not spec or not spec.submodule_search_locations:
        print("pyghidra_mcp not installed")
        return 1
    f = Path(list(spec.submodule_search_locations)[0]) / "mcp_tools.py"
    src = f.read_text(encoding="utf-8")
    if MARK in src:
        print("windows paths: already patched")
        return 0
    if src.count(OLD) != 1:
        print("windows paths: import_binary changed upstream, patch not applied")
        return 1
    f.write_text(src.replace(OLD, NEW), encoding="utf-8")
    print("windows paths: patched")
    return 0


if __name__ == "__main__":
    sys.exit(main())
