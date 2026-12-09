#!/usr/bin/env bash
# Makes a Linux server (Debian/Ubuntu) the GitHub Actions runner for re-env: the
# Kontrollzentrale CI (logic, Python and UI tests, the app started under Xvfb, the
# Windows build in Docker) then runs here instead of on GitHub's paid machines.
# Runs as your normal user (not root; sudo is asked for packages and the service).
#
#   bash setup-runner-linux.sh                 # install packages + runner, start it as a service
#   bash setup-runner-linux.sh --with-docker   # also install Docker (for the Windows build)
#   bash setup-runner-linux.sh --token <T>     # token from GitHub instead of gh / prompt
#   bash setup-runner-linux.sh --remove        # stop and unregister the runner
#
# Token: from `gh` when it is signed in on the server, else pasted from
# https://github.com/MrSpock222/re-env/settings/actions/runners/new (valid 1 hour).
set -euo pipefail
REPO="${KZ_RUNNER_REPO:-MrSpock222/re-env}"
DIR="${KZ_RUNNER_DIR:-$HOME/actions-runner-re-env}"
NAME="$(hostname -s)-re-env"
TOKEN="" DOCKER=0 REMOVE=0
while [ $# -gt 0 ]; do
  case "$1" in
    --token) TOKEN="$2"; shift 2 ;;
    --with-docker) DOCKER=1; shift ;;
    --remove) REMOVE=1; shift ;;
    -h|--help) sed -n '2,13p' "$0"; exit 0 ;;
    *) echo "unbekannt: $1" >&2; exit 2 ;;
  esac
done

say() { printf '\033[1m%s\033[0m\n' "$*"; }
die() { printf 'Fehler: %s\n' "$*" >&2; exit 1; }
[ "$(id -u)" != 0 ] || die "nicht als root starten, sondern als normaler Benutzer mit sudo"

token() { # registration | remove
  local t="$TOKEN"
  if [ -z "$t" ] && command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
    t="$(gh api -X POST "repos/$REPO/actions/runners/$1-token" --jq .token 2>/dev/null || true)"
  fi
  if [ -z "$t" ]; then
    echo "Token von https://github.com/$REPO/settings/actions/runners/new (der Wert hinter --token) einfügen:" >&2
    read -r t
  fi
  [ -n "$t" ] || die "kein Token"
  printf '%s' "$t"
}

if [ "$REMOVE" = 1 ]; then
  [ -f "$DIR/.runner" ] || die "kein Runner in $DIR"
  cd "$DIR"
  sudo ./svc.sh stop || true
  sudo ./svc.sh uninstall || true
  ./config.sh remove --token "$(token remove)"
  say "Runner abgemeldet. Den Ordner $DIR kannst du löschen."
  exit 0
fi

command -v apt-get >/dev/null || die "dieses Skript kennt nur Debian/Ubuntu (apt-get)"

# ---- packages: git, Python, Xvfb, the libraries Electron and Chromium need
pkg() { if apt-cache show "${1}t64" >/dev/null 2>&1; then echo "${1}t64"; else echo "$1"; fi; } # Ubuntu 24.04 renamed some
say "Pakete installieren (sudo) ..."
sudo apt-get update -q
sudo DEBIAN_FRONTEND=noninteractive apt-get install -yq --no-install-recommends \
  ca-certificates curl git tar unzip python3 python3-venv xvfb xauth fonts-liberation \
  libnss3 libnspr4 libgbm1 libdrm2 libxkbcommon0 libxss1 libxtst6 libxrandr2 libxcomposite1 \
  libxdamage1 libxfixes3 libpango-1.0-0 libcairo2 libsecret-1-0 \
  "$(pkg libgtk-3-0)" "$(pkg libasound2)" "$(pkg libatk-bridge2.0-0)" "$(pkg libatk1.0-0)" \
  "$(pkg libcups2)" "$(pkg libglib2.0-0)" "$(pkg libatspi2.0-0)"
python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' || die "python3 ist älter als 3.10"

if [ "$DOCKER" = 1 ] && ! command -v docker >/dev/null; then
  say "Docker installieren ..."
  sudo DEBIAN_FRONTEND=noninteractive apt-get install -yq docker.io
  sudo systemctl enable --now docker
fi
if command -v docker >/dev/null; then
  id -nG | tr ' ' '\n' | grep -qx docker || { sudo usermod -aG docker "$USER"; echo "$USER ist jetzt in der Gruppe docker (gilt für den Runner-Dienst)."; }
else
  echo "Hinweis: ohne Docker überspringt die CI den Windows-Build (--with-docker installiert es)."
fi

# ---- the runner
case "$(uname -m)" in x86_64) ARCH=linux-x64 ;; aarch64|arm64) ARCH=linux-arm64 ;; *) die "Architektur $(uname -m) wird nicht unterstützt" ;; esac
mkdir -p "$DIR"; cd "$DIR"
if [ -f .runner ]; then
  say "Runner ist schon eingerichtet ($DIR): Dienst wird neu gestartet (er aktualisiert sich selbst)."
  sudo ./svc.sh stop || true
  sudo ./svc.sh start
  exit 0
fi
VER="$(curl -fsSL https://api.github.com/repos/actions/runner/releases/latest | python3 -c 'import json,sys; print(json.load(sys.stdin)["tag_name"].lstrip("v"))')"
say "GitHub Actions Runner $VER ($ARCH) laden ..."
curl -fsSL -o runner.tar.gz "https://github.com/actions/runner/releases/download/v$VER/actions-runner-$ARCH-$VER.tar.gz"
tar xzf runner.tar.gz && rm runner.tar.gz
sudo ./bin/installdependencies.sh >/dev/null

say "$NAME bei $REPO anmelden ..."
./config.sh --url "https://github.com/$REPO" --token "$(token registration)" \
  --name "$NAME" --labels kontrollzentrale --work _work --unattended --replace
sudo ./svc.sh install "$USER"
sudo ./svc.sh start
say "Fertig: $NAME wartet auf Jobs."
echo "Übersicht: https://github.com/$REPO/settings/actions/runners"
echo "Neuen CI-Lauf starten: https://github.com/$REPO/actions/workflows/kontrollzentrale.yml (Run workflow)"
