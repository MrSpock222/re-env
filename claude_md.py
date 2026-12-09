"""Keeps the re-env section of the user's global Claude Code instructions current.

    python claude_md.py TEMPLATE [CLAUDE_MD]

Writes TEMPLATE (re-env's claude-global.md) into CLAUDE_MD (default ~/.claude/CLAUDE.md)
between the markers below, so every new project on this machine knows the environment.
Everything outside the markers stays as it is. A file without markers gets the section in
place of an older hand-written "# Reverse engineering environment" section, or appended.
A backup of the previous file goes next to it (CLAUDE.md.re-env.bak). Off: create
~/re-env/claude-md-off (RE_ENV_HOME is honoured).
"""
from __future__ import annotations

import os
import re
import sys
from pathlib import Path

BEGIN = "<!-- re-env:begin (written by re-env's installer from claude-global.md; edit it there) -->"
END = "<!-- re-env:end -->"
LEGACY = "# Reverse engineering environment"


def merge(current: str, section: str) -> str:
    block = f"{BEGIN}\n{section.strip()}\n{END}"
    if BEGIN.split(" (")[0] in current and END in current:
        start = current.index(BEGIN.split(" (")[0])
        stop = current.index(END, start) + len(END)
        return current[:start] + block + current[stop:]
    lines = current.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(LEGACY):
            j = next((k for k in range(i + 1, len(lines)) if re.match(r"# \S", lines[k])), len(lines))
            rest = "\n".join(lines[j:])
            head = "\n".join(lines[:i])
            return (head + "\n" if head else "") + block + ("\n\n" + rest if rest else "") + "\n"
    return (current.rstrip() + "\n\n" if current.strip() else "") + block + "\n"


def main() -> int:
    if len(sys.argv) < 2:
        print(__doc__)
        return 2
    root = Path(os.environ.get("RE_ENV_HOME", Path.home() / "re-env"))
    if (root / "claude-md-off").exists():
        print("claude_md: skipped (claude-md-off)")
        return 0
    section = Path(sys.argv[1]).read_text(encoding="utf-8")
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path.home() / ".claude" / "CLAUDE.md"
    raw = target.read_bytes() if target.exists() else b""
    crlf = b"\r\n" in raw
    current = raw.decode("utf-8").replace("\r\n", "\n")
    new = merge(current, section)
    if new == current:
        print(f"claude_md: {target} is current")
        return 0
    target.parent.mkdir(parents=True, exist_ok=True)
    if raw:
        target.with_name(target.name + ".re-env.bak").write_bytes(raw)
    target.write_bytes((new.replace("\n", "\r\n") if crlf else new).encode("utf-8"))
    print(f"claude_md: re-env section written to {target}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
