#!/bin/bash
# Installs or updates ARTEX (github.com/BaaRai/ARTEX, AGPL-3.0) on macOS with Docker Desktop.
#
# ARTEX is a self-hosted AI penetration-testing console. This script:
#   - clones the repository into ~/re-env/artex (or fetches it) and checks out the latest
#     release tag, so the Compose files match the images
#   - writes .env once (random PostgreSQL password and runner token), never overwrites it
#   - pins ARTEX_IMAGE_TAG to that release and runs the prebuilt GHCR images with the
#     Docker Desktop overlay (named volumes, so the agent isolation self-test passes)
#   - waits for http://127.0.0.1:8787/api/health and prints the one-time setup token
# The console binds 127.0.0.1 only. Running it again updates to the newest release.
# Usage: bash artex.sh [--tag vX.Y.Z] [--stop]
set -euo pipefail

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
DIR="$ROOT/artex"
REPO=https://github.com/BaaRai/ARTEX.git
TAG=""; STOP=0
while [ $# -gt 0 ]; do
  case "$1" in --tag) TAG="$2"; shift ;; --stop) STOP=1 ;; *) echo "unknown option $1"; exit 2 ;; esac
  shift
done
COMPOSE=(docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml)

say() { printf '\033[36m[artex]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[artex]\033[0m %s\n' "$*"; }

# Sets KEY=value in .env, keeping every other line.
set_env() {  # key value
  local tmp; tmp="$(mktemp)"
  awk -v k="$1" -v v="$2" '$0 ~ "^" k "=" { print k "=" v; f=1; next } { print } END { if (!f) print k "=" v }' \
    "$DIR/.env" > "$tmp"
  cat "$tmp" > "$DIR/.env" && rm -f "$tmp"
}

for c in git docker; do
  command -v "$c" >/dev/null || { echo "$c not found (ARTEX needs Git and Docker Desktop)"; exit 1; }
done
docker info >/dev/null 2>&1 || { echo "Docker is not running: start Docker Desktop and run this again"; exit 1; }

if [ "$STOP" = 1 ]; then cd "$DIR" && "${COMPOSE[@]}" down; exit; fi

# --- checkout at the release tag ---------------------------------------------------------
mkdir -p "$ROOT"
FRESH=0
if [ ! -d "$DIR/.git" ]; then
  say "clone $REPO"
  git clone --quiet "$REPO" "$DIR"
  FRESH=1
fi
git -C "$DIR" fetch --quiet --tags --force origin
if [ -z "$TAG" ]; then
  TAG="$(curl -fsSL -H 'User-Agent: re-env-installer' https://api.github.com/repos/BaaRai/ARTEX/releases/latest \
    | python3 -c 'import sys,json; print(json.load(sys.stdin)["tag_name"])')"
fi
PREV="$(git -C "$DIR" describe --tags --exact-match 2>/dev/null || true)"
git -C "$DIR" checkout --quiet --detach "refs/tags/$TAG"
if [ -n "$PREV" ] && [ "$PREV" != "$TAG" ]; then say "release $TAG (was $PREV)"; else say "release $TAG"; fi

# --- .env ------------------------------------------------------------------------------------
if [ ! -f "$DIR/.env" ]; then
  cp "$DIR/.env.example" "$DIR/.env" && chmod 600 "$DIR/.env"
  set_env POSTGRES_PASSWORD "$(openssl rand -hex 18)"
  set_env ARTEX_RUNNER_TOKEN "$(openssl rand -hex 32)"
  say ".env created (random database password and runner token)"
fi
set_env ARTEX_IMAGE_TAG "${TAG#v}"

# --- images and start ------------------------------------------------------------------------
cd "$DIR"
say "pull images (artex, runner, worker, egress proxy, postgres)"
"${COMPOSE[@]}" --profile build-only pull --quiet
"${COMPOSE[@]}" up -d --remove-orphans
OK=0
for _ in $(seq 60); do
  if curl -fsS -m 3 http://127.0.0.1:8787/api/health 2>/dev/null | grep -q '"ok":true'; then OK=1; break; fi
  sleep 2
done
if [ "$OK" = 1 ]; then say "running -> http://localhost:8787"
else warn "no answer from http://127.0.0.1:8787/api/health yet; check: ${COMPOSE[*]} logs --tail=120 artex"; fi
if [ "$FRESH" = 1 ]; then
  TOKEN=""
  for _ in $(seq 10); do
    TOKEN="$("${COMPOSE[@]}" logs artex 2>&1 | sed -n 's/.*Setup token for the \/setup page:[[:space:]]*\([^[:space:]]*\).*/\1/p' | tail -1)"
    [ -n "$TOKEN" ] && break
    sleep 1
  done
  if [ -n "$TOKEN" ]; then say "open http://localhost:8787, setup token: $TOKEN"
  else say "setup token: cd $DIR && ${COMPOSE[*]} logs artex | grep 'Setup token'"; fi
fi
# Images of earlier releases are no longer used.
docker images --format '{{.Repository}}:{{.Tag}}' | grep '^ghcr.io/baarai/artex' | grep -v ":${TAG#v}\$" \
  | while read -r img; do docker rmi "$img" >/dev/null 2>&1 && say "removed old image $img"; done || true
