#!/usr/bin/env bash
# CI helper: find a Python 3.10+ (setup-python's on GitHub runners, the machine's own on
# self-hosted ones) and hand it to the later steps as $PY.
set -u
for c in python3 python py; do
  command -v "$c" >/dev/null 2>&1 || continue
  args=(); [ "$c" = py ] && args=(-3)
  # the Windows Store stub "python3" exists but does not run: try it
  if "$c" ${args[@]+"${args[@]}"} -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    exe="$("$c" ${args[@]+"${args[@]}"} -c 'import sys; print(sys.executable)')"
    command -v cygpath >/dev/null 2>&1 && exe="$(cygpath -u "$exe")"   # Git Bash on Windows
    echo "Python: $exe ($("$exe" --version 2>&1))"
    [ -n "${GITHUB_ENV:-}" ] && echo "PY=$exe" >> "$GITHUB_ENV"
    exit 0
  fi
done
echo "::error::No Python 3.10+ on this machine (python3 / python / py). Install it, then restart the runner."
exit 1
