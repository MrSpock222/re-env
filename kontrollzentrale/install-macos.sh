#!/bin/bash
# Builds the Kontrollzentrale app on this Mac and puts it in ~/Applications (plus a link on
# the desktop). Built here, the app carries no quarantine flag, so macOS opens it without the
# Gatekeeper dialog. Needs Node.js (installed with Homebrew if missing).
#
#   bash kontrollzentrale/install-macos.sh            build if the sources changed, install
#   bash kontrollzentrale/install-macos.sh --force    build anyway
#   bash kontrollzentrale/install-macos.sh --open     ... and start it
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
ROOT="${RE_ENV_HOME:-$HOME/re-env}"
APP_DIR="$HOME/Applications"
FORCE=0; OPEN=0
for a in "$@"; do case "$a" in --force) FORCE=1 ;; --open) OPEN=1 ;; esac; done
say() { printf '\033[1;34m[kontrollzentrale]\033[0m %s\n' "$*"; }

if ! command -v npm >/dev/null; then
  command -v brew >/dev/null || { echo "Node.js fehlt und Homebrew auch: https://nodejs.org installieren"; exit 1; }
  say "Node.js wird installiert (Homebrew)"
  brew install node
fi

mkdir -p "$ROOT" "$APP_DIR"
cp "$HERE/../control_bridge.py" "$ROOT/"
STAMP="$ROOT/versions-kontrollzentrale.txt"
SUM="$(cd "$HERE" && find src build package.json package-lock.json ../control_bridge.py -type f -print0 | sort -z | xargs -0 shasum | shasum | cut -c1-16)"
if [ "$FORCE" = 0 ] && [ -d "$APP_DIR/Kontrollzentrale.app" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$SUM" ]; then
  say "aktuell ($SUM)"
else
  say "baue die App (ein bis zwei Minuten)"
  cd "$HERE"
  npm ci --no-audit --no-fund
  npx electron-builder --mac dir --publish never
  BUILT="$(ls -d dist/mac*/Kontrollzentrale.app | head -1)"
  osascript -e 'tell application "Kontrollzentrale" to quit' >/dev/null 2>&1 || true
  sleep 1
  rm -rf "$APP_DIR/Kontrollzentrale.app"
  ditto "$BUILT" "$APP_DIR/Kontrollzentrale.app"
  echo "$SUM" > "$STAMP"
  say "installiert: $APP_DIR/Kontrollzentrale.app"
fi
ln -sfn "$APP_DIR/Kontrollzentrale.app" "$HOME/Desktop/Kontrollzentrale.app"
say "Desktop: Kontrollzentrale (Doppelklick). Beim ersten Tool-Fenster fragt macOS nach Bildschirmaufnahme: erlauben, App neu starten."
[ "$OPEN" = 1 ] && open "$APP_DIR/Kontrollzentrale.app"
exit 0
