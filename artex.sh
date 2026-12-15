#!/bin/bash
# Installs or updates ARTEX on macOS with Docker Desktop, by default as artex-claude:
# ARTEX with Claude Code as its engine, no LLM API.
#
# Engine "claude" (default): our fork github.com/MrSpock222/artex-claude (private).
#   - clones it into ~/re-env/artex, or switches an existing ARTEX checkout to it (remote
#     `upstream` = BaaRai/ARTEX); .env, the database and all data stay
#   - merges new upstream ARTEX releases with claude/update.py (tests in Docker; on a
#     conflict or failure it keeps the last working build)
#   - builds all images from the checkout and starts ARTEX with ARTEX_ENGINE=claude-code,
#     the Docker Desktop overlay and the Ghidra sidecar
#   - starts the Claude Code launcher (claude/launcher.py) as the LaunchAgent
#     com.re-env.artex-claude-launcher (at login, restarted if it stops): pressing Start in
#     the ARTEX console then runs every planner/worker on Claude Code, live in the console
# Engine "api" (--api): ARTEX "normally" per Anthropic API, from the same artex-claude build,
#   database and port as "claude" (so switching keeps every task): ARTEX_ENGINE=api, the
#   launcher is stopped and removed, and ARTEX's own agents call the Anthropic API with an LLM
#   profile. The first time it asks for the API key (hidden input, re_start.py --api-setup),
#   stores it in ~/re-env/artex-claude/anthropic-api-key (mode 600) and puts it on the
#   "Anthropic API - <model> - <effort>" profiles ("... Opus 5.5 - high" becomes active).
#   --new-api-key asks again. Back to Claude Code: --engine claude. The Claude subscription
#   is never used as an API key.
#   --aimlapi: the same API mode, with AI/ML API (aimlapi.com, OpenAI-compatible) as the
#   provider: asks for its key (re_start.py --api-setup --provider aimlapi), stores it in
#   ~/re-env/artex-claude/aimlapi-api-key (mode 600), finds out which AI/ML API models the
#   key may use and creates "AI/ML API - <model> - <effort>" profiles for them; the first one
#   becomes the active profile. --aimlapi --new-api-key asks for that key again. Both
#   providers can be set up at once: --api makes the Anthropic profile active, --aimlapi the
#   AI/ML API one; without either (the nightly update) the profiles of every provider whose
#   key is stored are refreshed and the active one stays. The two are kept apart: ARTEX's
#   failover holds only profiles of the active provider (AI/ML API: the selected model is
#   retried, then Qwen4 as backup; never a Claude profile), and --engine claude makes a
#   Claude profile the active one again (re_start.py --claude-setup).
# Engine "upstream": the original ARTEX release with prebuilt GHCR images; its agents need an
#   LLM profile (API key) in ARTEX.
# The engine choice is remembered in ~/re-env/artex-claude/engine; the nightly re-env update
# runs this script again with the same engine. --no-update only switches/starts (no git
# pull, upstream merge or image build, unless the images are missing): the desktop icons
# "ARTEX per API" and "ARTEX per Claude Code" use it.
#
# Both: writes .env once (random PostgreSQL password and runner token), waits for
# http://127.0.0.1:8787/api/health, prints the one-time setup token on a fresh install and
# registers the Claude Code MCP server "artex" (artex_mcp.py). --connect-claude asks once for
# the console password (hidden input), checks it and stores it in ~/re-env/artex/.claude-mcp
# (mode 600); the launcher uses the same file.
# Usage: bash artex.sh [--engine claude|api|upstream | --api | --aimlapi] [--new-api-key] [--no-update]
#                      [--tag vX.Y.Z] [--stop] [--connect-claude]
set -euo pipefail

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
DIR="$ROOT/artex"
STATE_DIR="$ROOT/artex-claude"
ENGINE_FILE="$STATE_DIR/engine"
UPSTREAM_REPO=https://github.com/BaaRai/ARTEX.git
FORK_REPO=https://github.com/MrSpock222/artex-claude.git
LABEL=com.re-env.artex-claude-launcher
PLIST="$HOME/Library/LaunchAgents/$LABEL.plist"
PY="$ROOT/venv/bin/python"
ENGINE=""; TAG=""; STOP=0; CONNECT=0; NEWKEY=0; NOUPDATE=0; PROVIDER=auto
while [ $# -gt 0 ]; do
  case "$1" in
    --engine) ENGINE="$2"; shift ;; --tag) TAG="$2"; shift ;; --stop) STOP=1 ;; --connect-claude) CONNECT=1 ;;
    --api) ENGINE=api; PROVIDER=anthropic ;; --aimlapi) ENGINE=api; PROVIDER=aimlapi ;; --new-api-key) NEWKEY=1 ;;
    --no-update) NOUPDATE=1 ;;
    *) echo "unknown option $1"; exit 2 ;;
  esac
  shift
done

say() { printf '\033[36m[artex]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[artex]\033[0m %s\n' "$*"; }

# Sets KEY=value in .env, keeping every other line.
set_env() {  # key value
  local tmp; tmp="$(mktemp)"
  awk -v k="$1" -v v="$2" '$0 ~ "^" k "=" { print k "=" v; f=1; next } { print } END { if (!f) print k "=" v }' \
    "$DIR/.env" > "$tmp"
  cat "$tmp" > "$DIR/.env" && rm -f "$tmp"
}

# --- engine choice ---------------------------------------------------------------------------
mkdir -p "$STATE_DIR"
if [ -z "$ENGINE" ]; then
  ENGINE="$(head -n1 "$ENGINE_FILE" 2>/dev/null | tr -d '[:space:]' || true)"
fi
case "$ENGINE" in claude|api|upstream) ;; *) ENGINE=claude ;; esac
printf '%s\n' "$ENGINE" > "$ENGINE_FILE"

if [ "$ENGINE" = upstream ]; then
  COMPOSE=(docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml)
else
  COMPOSE=(docker compose -f docker-compose.yml -f docker-compose.desktop.yml)
  if [ -f "$DIR/docker-compose.ghidra.yml" ]; then COMPOSE+=(-f docker-compose.ghidra.yml); fi
  COMPOSE+=(-f docker-compose.claude.yml)
  # The same build runs both ways: Claude Code launcher, or ARTEX's own agents per API.
  if [ "$ENGINE" = api ]; then export ARTEX_ENGINE=api; else export ARTEX_ENGINE=claude-code; fi
fi

# --- Claude Code launcher (LaunchAgent) ----------------------------------------------------------
stop_launcher() {
  launchctl bootout "gui/$(id -u)/$LABEL" >/dev/null 2>&1 || true
  # A launcher started by hand holds the lock file; its PID is in it.
  local pid; pid="$(head -n1 "$STATE_DIR/launcher.lock" 2>/dev/null || true)"
  if [[ "$pid" =~ ^[0-9]+$ ]] && ps -p "$pid" -o command= 2>/dev/null | grep -q launcher.py; then
    kill "$pid" 2>/dev/null || true
  fi
}

unregister_launcher() {
  stop_launcher
  if [ -f "$PLIST" ]; then rm -f "$PLIST"; say "LaunchAgent $LABEL removed"; fi
}

start_launcher() {
  local script="$DIR/claude/launcher.py"
  [ -f "$script" ] || { warn "no $script: launcher not started"; return 0; }
  [ -x "$PY" ] || { warn "no re-env venv: run install-macos.sh first; launcher not started"; return 0; }
  [ -f "$DIR/.claude-mcp" ] || warn "launcher needs the console password: set it at http://localhost:8787, then run: bash artex.sh --connect-claude"
  mkdir -p "$HOME/Library/LaunchAgents" "$ROOT/logs"
  # launchd starts with a minimal PATH; the launcher also looks in ~/.local/bin and Homebrew.
  cat > "$PLIST" <<EOF
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
  <key>Label</key><string>$LABEL</string>
  <key>ProgramArguments</key><array><string>$PY</string><string>$script</string></array>
  <key>WorkingDirectory</key><string>$DIR/claude</string>
  <key>EnvironmentVariables</key><dict>
    <key>PATH</key><string>$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin</string>
  </dict>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>ThrottleInterval</key><integer>30</integer>
  <key>StandardOutPath</key><string>$ROOT/logs/artex-claude-launcher.out</string>
  <key>StandardErrorPath</key><string>$ROOT/logs/artex-claude-launcher.out</string>
</dict></plist>
EOF
  stop_launcher
  launchctl bootstrap "gui/$(id -u)" "$PLIST"
  say "Claude Code launcher running (LaunchAgent $LABEL, log: $ROOT/logs/artex-claude-launcher.log)"
}

for c in git docker; do
  command -v "$c" >/dev/null || { echo "$c not found (ARTEX needs Git and Docker Desktop)"; exit 1; }
done
DOCKER_UP=1; docker info >/dev/null 2>&1 || DOCKER_UP=0

if [ "$STOP" = 1 ]; then
  stop_launcher
  if [ "$DOCKER_UP" = 0 ]; then warn "Docker is not running; nothing else to stop"; exit 0; fi
  cd "$DIR" && "${COMPOSE[@]}" down; exit
fi
[ "$DOCKER_UP" = 1 ] || { echo "Docker is not running: start Docker Desktop and run this again"; exit 1; }

# --- Claude Code MCP server "artex" -----------------------------------------------------------
HERE="$(cd "$(dirname "$0")" && pwd)"
# API mode: key and "Anthropic API" / "AI/ML API" profiles in ARTEX (asks for the key the first time).
api_setup() {
  [ -x "$PY" ] || { warn "no re-env venv: run install-macos.sh first, then: bash artex.sh --api"; return 0; }
  if [ ! -f "$DIR/.claude-mcp" ]; then
    warn "API setup needs the console password: set it at http://localhost:8787, then run: bash artex.sh --connect-claude"
    return 0
  fi
  local rs="$HERE/re_start.py"; [ -f "$rs" ] || rs="$ROOT/re_start.py"
  local extra=(--provider "$PROVIDER"); [ "$NEWKEY" = 1 ] && extra+=(--new-api-key)
  local again="--api"; [ "$PROVIDER" = aimlapi ] && again="--aimlapi"
  "$PY" "$rs" --api-setup "${extra[@]}" || warn "API setup not finished; run again: bash artex.sh $again --new-api-key"
}
# Claude Code engine: a Claude profile is the active one again (after "ARTEX per DeepSeek").
claude_setup() {
  [ -x "$PY" ] && [ -f "$DIR/.claude-mcp" ] || return 0
  local rs="$HERE/re_start.py"; [ -f "$rs" ] || rs="$ROOT/re_start.py"
  "$PY" "$rs" --claude-setup || warn "could not set the Claude Code profile; RE Start does it at its next start"
}
register_mcp() {
  cp "$HERE/artex_mcp.py" "$ROOT/"
  [ -x "$PY" ] || { warn "no re-env venv: run install-macos.sh first, then this again for the MCP server"; return 0; }
  command -v claude >/dev/null || { warn "claude CLI not found: MCP server \"artex\" not registered"; return 0; }
  if claude mcp get artex 2>/dev/null | grep -q artex_mcp.py; then return 0; fi
  claude mcp remove -s user artex >/dev/null 2>&1 || true
  claude mcp add -s user artex -- "$PY" "$ROOT/artex_mcp.py" >/dev/null \
    && say "MCP server \"artex\" registered for Claude Code (restart Claude Code to load it)"
}

if [ "$CONNECT" = 1 ]; then
  printf 'ARTEX console password (the one you chose on first login): '
  read -rs PW; echo
  BODY="$(PW="$PW" python3 -c 'import json,os; print(json.dumps({"username":"ARTEX","password":os.environ["PW"]}))')"
  if ! curl -fsS -m 10 -H 'Content-Type: application/json' --data-binary @- http://127.0.0.1:8787/api/auth/login \
       <<<"$BODY" >/dev/null; then
    echo "login failed (set the password at http://localhost:8787 first)"; exit 1
  fi
  ( umask 077; printf '%s\n' "$PW" > "$DIR/.claude-mcp" )
  PW=""; BODY=""
  register_mcp
  if [ "$ENGINE" = claude ]; then start_launcher; claude_setup; fi
  if [ "$ENGINE" = api ]; then api_setup; fi
  say "password stored in $DIR/.claude-mcp; Claude Code can use ARTEX after a restart"
  exit 0
fi

mkdir -p "$ROOT"
FRESH=0
[ -d "$DIR/.git" ] || FRESH=1
# --no-update: only switch the engine and start, when the artex-claude build is already there.
QUICK=0
if [ "$NOUPDATE" = 1 ] && [ "$FRESH" = 0 ] && [ "$ENGINE" != upstream ] \
   && [ "$(git -C "$DIR" remote get-url origin 2>/dev/null)" = "$FORK_REPO" ] \
   && docker image inspect artex-claude:local >/dev/null 2>&1; then
  QUICK=1
fi

if [ "$QUICK" = 1 ]; then
  say "artex-claude $(git -C "$DIR" rev-parse --short HEAD) (no update: --no-update)"
elif [ "$ENGINE" != upstream ]; then
  # --- checkout: our fork on main, upstream as second remote -------------------------------------
  if [ "$FRESH" = 1 ]; then
    say "clone $FORK_REPO"
    git clone --quiet -c core.autocrlf=false "$FORK_REPO" "$DIR"
  else
    ORIGIN="$(git -C "$DIR" remote get-url origin 2>/dev/null || true)"
    if [ "$ORIGIN" != "$FORK_REPO" ]; then
      say "switching $DIR to artex-claude (was $ORIGIN); .env and data stay"
      git -C "$DIR" remote set-url origin "$FORK_REPO"
    fi
  fi
  git -C "$DIR" config core.autocrlf false
  git -C "$DIR" remote get-url upstream >/dev/null 2>&1 || git -C "$DIR" remote add upstream "$UPSTREAM_REPO"
  git -C "$DIR" fetch --quiet origin
  git -C "$DIR" fetch --quiet --tags --force upstream
  if [ "$(git -C "$DIR" rev-parse --abbrev-ref HEAD 2>/dev/null)" != main ]; then
    git -C "$DIR" checkout --quiet -B main origin/main
  elif ! git -C "$DIR" merge --quiet --ff-only origin/main >/dev/null 2>&1; then
    # main holds local upstream merges from update.py: merge our fork changes on top.
    if ! git -C "$DIR" merge --quiet --no-edit origin/main >/dev/null 2>&1; then
      git -C "$DIR" merge --abort >/dev/null 2>&1 || true
      warn "artex-claude changes from GitHub conflict with local upstream merges; kept the current build"
    fi
  fi
  say "artex-claude $(git -C "$DIR" rev-parse --short HEAD)"
else
  # --- checkout: original ARTEX at the release tag -----------------------------------------------
  if [ "$FRESH" = 1 ]; then
    say "clone $UPSTREAM_REPO"
    git clone --quiet "$UPSTREAM_REPO" "$DIR"
  elif [ "$(git -C "$DIR" remote get-url origin 2>/dev/null)" != "$UPSTREAM_REPO" ]; then
    warn "switching back from artex-claude to the original ARTEX; the database may already have a newer schema"
    git -C "$DIR" remote set-url origin "$UPSTREAM_REPO"
  fi
  unregister_launcher
  git -C "$DIR" fetch --quiet --tags --force origin
  if [ -z "$TAG" ]; then
    TAG="$(curl -fsSL -H 'User-Agent: re-env-installer' https://api.github.com/repos/BaaRai/ARTEX/releases/latest \
      | python3 -c 'import sys,json; print(json.load(sys.stdin)["tag_name"])')"
  fi
  PREV="$(git -C "$DIR" describe --tags --exact-match 2>/dev/null || true)"
  git -C "$DIR" checkout --quiet --detach "refs/tags/$TAG"
  if [ -n "$PREV" ] && [ "$PREV" != "$TAG" ]; then say "release $TAG (was $PREV)"; else say "release $TAG"; fi
fi

# --- .env ------------------------------------------------------------------------------------
if [ ! -f "$DIR/.env" ]; then
  cp "$DIR/.env.example" "$DIR/.env" && chmod 600 "$DIR/.env"
  set_env POSTGRES_PASSWORD "$(openssl rand -hex 18)"
  set_env ARTEX_RUNNER_TOKEN "$(openssl rand -hex 32)"
  say ".env created (random database password and runner token)"
fi
if [ "$ENGINE" = upstream ]; then set_env ARTEX_IMAGE_TAG "${TAG#v}"; else set_env ARTEX_ENGINE "$ARTEX_ENGINE"; fi

# --- images and start ------------------------------------------------------------------------
cd "$DIR"
# API mode: no Claude Code launcher (it only works with ARTEX_ENGINE=claude-code).
if [ "$ENGINE" = api ]; then unregister_launcher; fi
if [ "$QUICK" = 1 ]; then
  :
elif [ "$ENGINE" != upstream ]; then
  if [ -x "$PY" ]; then
    say "checking for a new upstream ARTEX release (claude/update.py)"
    set +e
    "$PY" "$DIR/claude/update.py" --no-restart 2>&1 | sed 's/^/  /'
    CODE="${PIPESTATUS[0]}"
    set -e
    case "$CODE" in
      0) ;;
      2) warn "the new upstream release conflicts with artex-claude; kept the last working build (see the log above)" ;;
      3) warn "the new upstream release failed tests or build; rolled back to the last working build" ;;
      *) warn "update check failed ($CODE); continuing with the current build" ;;
    esac
  else
    warn "no re-env venv: upstream update check skipped"
  fi
  say "build images (artex-claude, runner, worker, egress proxy; first time ~10 min)"
  "${COMPOSE[@]}" --profile build-only build --quiet
  "${COMPOSE[@]}" pull --quiet --ignore-buildable
else
  say "pull images (artex, runner, worker, egress proxy, postgres)"
  "${COMPOSE[@]}" --profile build-only pull --quiet
fi
"${COMPOSE[@]}" up -d --remove-orphans
OK=0
for _ in $(seq 60); do
  if curl -fsS -m 3 http://127.0.0.1:8787/api/health 2>/dev/null | grep -q '"ok":true'; then OK=1; break; fi
  sleep 2
done
if [ "$OK" = 1 ]; then say "running ($ENGINE engine$([ "$ENGINE" = api ] && echo ': ARTEX agents call the LLM API of their profile')) -> http://localhost:8787"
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
register_mcp
# Results and uploads in the Downloads folder (Niklas' wish 2026-12-15): ~/Downloads/ARTEX-Tasks
# is a link to ARTEX's task folders, so whatever the agents write is there at once. A link and
# not a mount: the agents and the sandbox get no access to Downloads. Off: remove the link.
task_link() {
  local link="$HOME/Downloads/ARTEX-Tasks"
  mkdir -p "$DIR/data/tasks"
  if [ -L "$link" ]; then ln -sfn "$DIR/data/tasks" "$link"
  elif [ ! -e "$link" ] && [ -d "$HOME/Downloads" ]; then
    ln -s "$DIR/data/tasks" "$link" && say "task folders in Downloads: $link"
  fi
}
task_link || warn "could not create ~/Downloads/ARTEX-Tasks"
[ -f "$DIR/.claude-mcp" ] || say "to let Claude Code drive ARTEX: set the console password, then run: bash artex.sh --connect-claude"
if [ "$ENGINE" = claude ]; then start_launcher; [ "$OK" = 1 ] && claude_setup; fi
if [ "$ENGINE" = api ] && [ "$OK" = 1 ]; then api_setup; fi
# Images that are no longer used.
KEEP='^$'
if [ "$ENGINE" = upstream ]; then KEEP=":${TAG#v}\$"; fi
docker images --format '{{.Repository}}:{{.Tag}}' | grep '^ghcr.io/baarai/artex' | grep -v "$KEEP" \
  | while read -r img; do docker rmi "$img" >/dev/null 2>&1 && say "removed old image $img"; done || true
