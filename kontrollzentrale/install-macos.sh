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

# A stable signature: macOS ties Screen Recording and Accessibility to the app's signature.
# Ad hoc signed, every rebuild was a new app and the permissions were lost. A self-signed
# code-signing certificate made once on this Mac (login keychain, never leaves it) keeps the
# same identity across rebuilds, so the permissions stay.
SIGN_CN="Kontrollzentrale Local Signing"
KEYCHAIN="$HOME/Library/Keychains/login.keychain-db"
ensure_identity() {
  security find-certificate -c "$SIGN_CN" "$KEYCHAIN" >/dev/null 2>&1 && return 0
  say "lege das lokale Signatur-Zertifikat an ($SIGN_CN, nur in deinem Schlüsselbund)"
  local t; t="$(mktemp -d)"
  /usr/bin/openssl req -x509 -newkey rsa:2048 -nodes -days 3650 -subj "/CN=$SIGN_CN" \
    -keyout "$t/key.pem" -out "$t/cert.pem" \
    -addext "basicConstraints=critical,CA:false" -addext "keyUsage=critical,digitalSignature" \
    -addext "extendedKeyUsage=critical,codeSigning" >/dev/null 2>&1 || { rm -rf "$t"; return 1; }
  /usr/bin/openssl pkcs12 -export -inkey "$t/key.pem" -in "$t/cert.pem" -name "$SIGN_CN" \
    -out "$t/id.p12" -passout pass:kz >/dev/null 2>&1 || { rm -rf "$t"; return 1; }
  security import "$t/id.p12" -k "$KEYCHAIN" -P kz -T /usr/bin/codesign >/dev/null || { rm -rf "$t"; return 1; }
  rm -rf "$t"
}
sign_app() {   # $1 = app bundle
  if ensure_identity && codesign --force --deep --sign "$SIGN_CN" "$1" 2>/dev/null \
     && codesign --verify --deep --strict "$1" 2>/dev/null; then
    say "signiert mit $SIGN_CN (Freigaben bleiben bei künftigen Updates erhalten)"
    return 0
  fi
  say "WARNUNG: lokale Signatur ging nicht, die App bleibt ad hoc signiert (Freigaben nach jedem Update neu erteilen)"
  return 1
}

if ! command -v npm >/dev/null; then
  command -v brew >/dev/null || { echo "Node.js fehlt und Homebrew auch: https://nodejs.org installieren"; exit 1; }
  say "Node.js wird installiert (Homebrew)"
  brew install node
fi

mkdir -p "$ROOT" "$APP_DIR"
# The bridge imports re_start.py from the suite: copy both, so the model list and the
# start options always match this app (otherwise an older ~/re-env/re_start.py still
# offers e.g. Fable).
cp "$HERE/../control_bridge.py" "$HERE/../re_start.py" "$HERE/../re_gui.py" "$HERE/../workspace.py" "$HERE/../requirements.txt" "$HERE/../patch_pyghidra_gui.py" "$ROOT/"
# the tool container (Ghidra Live, ImHex, DIE inside the app) is built from this folder
rm -rf "$ROOT/gui-container" && cp -R "$HERE/../gui-container" "$ROOT/gui-container"
STAMP="$ROOT/versions-kontrollzentrale.txt"
SUM="$(cd "$HERE" && find src build package.json package-lock.json ../control_bridge.py ../re_start.py -type f -print0 | sort -z | xargs -0 shasum | shasum | cut -c1-16)"
if [ "$FORCE" = 0 ] && [ -d "$APP_DIR/Kontrollzentrale.app" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$SUM" ]; then
  say "aktuell ($SUM)"
else
  say "baue die App (ein bis zwei Minuten)"
  cd "$HERE"
  npm ci --no-audit --no-fund
  npx electron-builder --mac dir --publish never
  BUILT="$(ls -d dist/mac*/Kontrollzentrale.app | head -1)"
  # macOS may ask once whether codesign may use the key: "Immer erlauben"
  SIGNED=0; sign_app "$BUILT" && SIGNED=1
  osascript -e 'tell application "Kontrollzentrale" to quit' >/dev/null 2>&1 || true
  sleep 1
  rm -rf "$APP_DIR/Kontrollzentrale.app"
  ditto "$BUILT" "$APP_DIR/Kontrollzentrale.app"
  echo "$SUM" > "$STAMP"
  say "installiert: $APP_DIR/Kontrollzentrale.app"
  # first build with the stable signature: the old permission entries belong to an ad hoc
  # signature that no longer exists; clear them once so macOS asks again for the real app
  MARK="$ROOT/.kz-stable-signature"
  if [ "$SIGNED" = 1 ] && [ ! -f "$MARK" ]; then
    tccutil reset ScreenCapture dev.re-env.kontrollzentrale >/dev/null 2>&1 || true
    tccutil reset Accessibility dev.re-env.kontrollzentrale >/dev/null 2>&1 || true
    touch "$MARK"
    say "Freigaben einmalig zurückgesetzt: beim nächsten Start Bildschirmaufnahme und (beim ersten Klick ins Monitorbild) Bedienungshilfen erlauben. Ab jetzt bleiben sie."
  fi
fi
ln -sfn "$APP_DIR/Kontrollzentrale.app" "$HOME/Desktop/Kontrollzentrale.app"
say "Desktop: Kontrollzentrale (Doppelklick). macOS fragt einmal nach Bildschirmaufnahme und (beim ersten Klick ins Monitorbild) nach Bedienungshilfen: erlauben, App neu starten."
[ "$OPEN" = 1 ] && open "$APP_DIR/Kontrollzentrale.app"
exit 0
