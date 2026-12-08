#!/bin/bash
# Keeps the reverse-engineering toolbox (and ARTEX, if installed) up to date on macOS.
#
# One run:
#   1. pulls this repository (fast-forward only), so reviewed changes such as a new skill
#      version arrive first
#   2. runs install-macos.sh --update: Homebrew packages, Ghidra (SHA-256 from its release
#      notes), Python tools, capa rules, DIE and ImHex, r2mcp
#   3. updates ARTEX (artex.sh: artex-claude merges new upstream releases, or the latest release with --engine upstream) when ~/re-env/artex exists and Docker runs
# Each run writes a log to ~/re-env/logs (the last 20 are kept).
#
# Usage: bash update-macos.sh [--no-artex]
#        bash update-macos.sh --register [--at HH:MM]   launchd job, daily (default 04:00);
#                                                      a run missed while the Mac slept
#                                                      starts when it wakes
#        bash update-macos.sh --unregister
set -uo pipefail

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
HERE="$(cd "$(dirname "$0")" && pwd)"
LABEL=com.re-env.update
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
REGISTER=0; UNREGISTER=0; AT=04:00; ARTEX=1
while [ $# -gt 0 ]; do
  case "$1" in
    --register) REGISTER=1 ;; --unregister) UNREGISTER=1 ;; --no-artex) ARTEX=0 ;;
    --at) AT="$2"; shift ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
  shift
done

say() { printf '\033[36m[re-env update]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[re-env update]\033[0m %s\n' "$*"; }

if [ "$UNREGISTER" = 1 ]; then
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  rm -f "$PLIST"
  say "launchd job $LABEL removed"
  exit 0
fi

if [ "$REGISTER" = 1 ]; then
  H="${AT%%:*}"; M="${AT##*:}"
  EXTRA=""; [ "$ARTEX" = 0 ] && EXTRA="<string>--no-artex</string>"
  mkdir -p "$(dirname "$PLIST")" "$ROOT/logs"
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key>
  <array><string>/bin/bash</string><string>$HERE/update-macos.sh</string>$EXTRA</array>
  <key>StartCalendarInterval</key>
  <dict><key>Hour</key><integer>$((10#$H))</integer><key>Minute</key><integer>$((10#$M))</integer></dict>
  <key>EnvironmentVariables</key>
  <dict>
    <key>PATH</key><string>/opt/homebrew/bin:/usr/local/bin:$HOME/.docker/bin:$HOME/.local/bin:/usr/bin:/bin:/usr/sbin:/sbin</string>
    <key>RE_ENV_HOME</key><string>$ROOT</string>
  </dict>
  <key>StandardOutPath</key><string>$ROOT/logs/launchd.log</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/launchd.log</string>
  <key>LowPriorityIO</key><true/>
  <key>Nice</key><integer>5</integer>
</dict>
</plist>
EOF
  launchctl bootout "gui/$(id -u)/$LABEL" 2>/dev/null || true
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  say "launchd job $LABEL runs daily at $AT (a run missed while the Mac slept starts on wake)"
  say "run it now: launchctl kickstart gui/$(id -u)/$LABEL   logs: $ROOT/logs"
  exit 0
fi

mkdir -p "$ROOT/logs"
LOG="$ROOT/logs/update-$(date +%Y-%m-%d_%H%M%S).log"
exec > >(tee -a "$LOG") 2>&1
FAILED=""

# 1. this repository
if [ -d "$HERE/.git" ]; then
  say "git pull"
  git -C "$HERE" pull --ff-only || warn "git pull failed (local changes or offline), continuing with this version"
fi

# 2. toolbox (a new bash, so a script changed by the pull is read anew)
GUI=""; [ -d "$ROOT/apps" ] || GUI="--no-gui"
bash "$HERE/install-macos.sh" --update $GUI || FAILED="$FAILED toolbox"

# 3. ARTEX
if [ "$ARTEX" = 1 ] && [ -d "$ROOT/artex/.git" ]; then
  if docker info >/dev/null 2>&1; then
    bash "$HERE/artex.sh" || FAILED="$FAILED ARTEX"
  else
    warn "Docker Desktop is not running: ARTEX is updated on the next run"
  fi
fi

if [ -n "$FAILED" ]; then warn "finished with problems:$FAILED"; else say "everything up to date"; fi
ls -1t "$ROOT"/logs/update-*.log 2>/dev/null | tail -n +21 | while read -r f; do rm -f "$f"; done
[ -z "$FAILED" ]
