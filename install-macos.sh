#!/bin/bash
# Reverse-engineering toolbox for Claude Code on macOS (Apple Silicon or Intel).
# Installs into ~/re-env (idempotent, no sudo):
#   - Homebrew packages: uv, radare2, yara, binwalk, upx
#   - ImHex app (GitHub release DMG, unless --no-gui)
#   - Microsoft OpenJDK 25 (or an installed JDK 25), Ghidra 12.2 (official zip, SHA-256
#     checked, decompiler built for this Mac), pyghidra-mcp
#   - Python venv: capa (+ rules), FLOSS, YARA, LIEF, r2pipe, Frida (+ die-python on Intel)
#   - Detect It Easy app (its diec also serves the re-tools DIE scan on Apple Silicon),
#     r2mcp (radare2's own MCP server)
# Registers the Claude Code MCP servers "re-tools", "ghidra", "ghidra-live" (and "radare2"
# when r2mcp built), adds Claude Code hooks that bring Ghidra Live / the log window to the
# front whenever Claude uses them (touch ~/re-env/focus-off to stop that), and puts
# launchers on the desktop:
#   "Ghidra Live (Claude).command"   Ghidra window that Claude drives over MCP (live mode)
#   "Claude RE-Protokoll.command"    live log of every re-tools call
#   "ARTEX per API.command"          ARTEX with its own agents on the Anthropic API (API key)
#   "ARTEX per DeepSeek.command"     the same, with DeepSeek V4.1 Flash through AI/ML API
#   "ARTEX per Claude Code.command"  ARTEX back on Claude Code (artex-claude launcher)
# Usage: bash install-macos.sh [--no-gui] [--force] [--update]
#   --update brings an existing install to the latest releases (update-macos.sh calls it):
#   Homebrew packages, Ghidra (checked against the SHA-256 in its release notes), the Python
#   tools within their major version (a smoke test of re-tools decides, else the pinned set
#   stays), capa rules matching the installed capa, DIE and ImHex, r2mcp. Versions are
#   recorded in ~/re-env/versions.txt. The skill stays pinned to skill-manifest.txt.
set -euo pipefail

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
GHIDRA_TAG="Ghidra_12.2_build"
GHIDRA_SHA="2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67"
CAPA_RULES_TAG="v10.0.0"   # matches flare-capa in requirements.txt
# Commit of the reviewed skill version (v2.2.10); skill-manifest.txt holds its file hashes.
SKILL_REF="c0bc5ddbca265ce82b13404fd21d91f621ee1fc7"
HERE="$(cd "$(dirname "$0")" && pwd)"
GUI=1; FORCE=0; UPDATE=0
for a in "$@"; do
  case "$a" in --no-gui) GUI=0 ;; --force) FORCE=1 ;; --update) UPDATE=1 ;; *) echo "unknown option $a"; exit 2 ;; esac
done

ARCH="$(uname -m)"   # arm64 or x86_64
LSREGISTER=/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister

say() { printf '\033[36m[re-env]\033[0m %s\n' "$*"; }
warn() { printf '\033[33m[re-env]\033[0m %s\n' "$*"; }

# URL of the first asset of a GitHub release whose name matches an extended regex.
asset_url() {  # repo tag(or "latest") regex
  local api="https://api.github.com/repos/$1/releases/latest"
  [ "$2" != latest ] && api="https://api.github.com/repos/$1/releases/tags/$2"
  curl -fsSL -H 'User-Agent: re-env-installer' "$api" \
    | python3 -c 'import sys,json,re
for a in json.load(sys.stdin)["assets"]:
    if re.search(sys.argv[1], a["name"], re.I): print(a["browser_download_url"]); break' "$3"
}

# Latest release of a repo as "tag<TAB>sha256", the SHA-256 taken from the release notes
# (Ghidra publishes it there; empty for other projects).
latest_release() {  # repo
  curl -fsSL -H 'User-Agent: re-env-installer' "https://api.github.com/repos/$1/releases/latest" \
    | python3 -c 'import sys,json,re
r=json.load(sys.stdin); m=re.search(r"SHA-256:\s*`?([0-9a-fA-F]{64})", r.get("body") or "")
print(r["tag_name"] + "\t" + (m.group(1).lower() if m else ""))'
}

# versions.txt: name=version of everything installed from a moving release.
VERSIONS="$ROOT/versions.txt"
ver_get() {  # name
  if [ -f "$VERSIONS" ]; then sed -n "s/^$1=//p" "$VERSIONS" | head -1; fi
}
ver_set() {  # name value
  local tmp; tmp="$(mktemp)"
  { if [ -f "$VERSIONS" ]; then grep -v "^$1=" "$VERSIONS" || true; fi; echo "$1=$2"; } | sort > "$tmp"
  mv "$tmp" "$VERSIONS"
}

# Whether an app needs (re)installing; sets APP_TAG to the latest release tag when known.
want_app() {  # name check-path repo
  APP_TAG=""
  if [ ! -e "$2" ] || [ "$FORCE" = 1 ]; then return 0; fi
  [ "$UPDATE" = 1 ] || return 1
  APP_TAG="$(latest_release "$3" | cut -f1 || true)"
  [ -n "$APP_TAG" ] && [ "$APP_TAG" != "$(ver_get "$1")" ]
}

# Make an app double-clickable: no quarantine flag, and a fresh LaunchServices record.
# An app that LaunchServices registered while it was still being copied keeps a stale
# record ("incorrect executable format", -10661) even though its binary runs fine.
register_app() {  # path.app
  xattr -dr com.apple.quarantine "$1" 2>/dev/null || true
  "$LSREGISTER" -f "$1" >/dev/null 2>&1 || true
}

# Copy the first .app of a DMG to target.app. ditto keeps symlinks, signatures and
# extended attributes; the copy goes to a .partial folder first and is renamed when
# complete, so neither Spotlight nor LaunchServices ever sees a half-copied app.
install_dmg_app() {  # url target.app
  local url="$1" dest="$2" dmg=/tmp/re-env-app.dmg mnt="" ok=0
  rm -rf "$dest.partial" "$dmg"
  curl -fL -o "$dmg" "$url" || return 1
  mnt="$(hdiutil attach -nobrowse -readonly -noautoopen "$dmg" | awk -F'\t' '/\/Volumes\//{print $NF}' | tail -1)"
  if [ -n "$mnt" ]; then
    local apps=("$mnt"/*.app)
    if [ -d "${apps[0]}" ] && ditto "${apps[0]}" "$dest.partial"; then
      rm -rf "$dest" && mv "$dest.partial" "$dest" && ok=1
    fi
    hdiutil detach -quiet "$mnt" || true
  fi
  rm -rf "$dmg" "$dest.partial"
  [ "$ok" = 1 ] && register_app "$dest"
  [ "$ok" = 1 ]
}

# Unpack a zip. macOS unzip chokes on some UTF-8 names (an umlaut in capa-rules); ditto does not.
unzip_to() {  # zip dir
  mkdir -p "$2" && ditto -x -k "$1" "$2"
}

if ! command -v brew >/dev/null; then
  echo "Homebrew is missing. Install it first (asks for your password):"
  echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  exit 1
fi
mkdir -p "$ROOT" "$ROOT/apps" "$ROOT/ghidra-projects" "$ROOT/ghidra-live"
cp "$HERE/re_mcp.py" "$HERE/ghidra_mcp.py" "$HERE/mcp_check.py" "$HERE/re-focus.sh" "$HERE/workspace.py" "$HERE/patch_pyghidra_gui.py" "$HERE/re_start.py" "$HERE/ghidra_follow.py" "$HERE/control_bridge.py" "$HERE/re_gui.py" "$HERE/requirements.txt" "$ROOT/"
rm -rf "$ROOT/gui-container" && cp -R "$HERE/gui-container" "$ROOT/gui-container"   # tool container (re_gui.py)
chmod +x "$ROOT/re-focus.sh"

say "Homebrew packages"
brew install uv radare2 yara binwalk upx
if [ "$UPDATE" = 1 ]; then
  brew update --quiet || warn "brew update failed"
  brew upgrade uv radare2 yara binwalk upx || warn "brew upgrade failed"
fi

# --- JDK 25 ----------------------------------------------------------------------
JDK="$(/usr/libexec/java_home -F -v 25 2>/dev/null || true)"   # -F: no fallback to other versions
if [ -z "$JDK" ]; then
  JDK="$ROOT/jdk/Contents/Home"
  if [ ! -x "$JDK/bin/java" ]; then
    JARCH=aarch64; [ "$ARCH" = x86_64 ] && JARCH=x64
    say "download Microsoft OpenJDK 25 ($JARCH)"
    curl -fL -o /tmp/jdk25.tgz "https://aka.ms/download-jdk/microsoft-jdk-25-macos-$JARCH.tar.gz"
    rm -rf "$ROOT/jdk" && mkdir -p "$ROOT/jdk"
    tar xzf /tmp/jdk25.tgz -C "$ROOT/jdk" --strip-components=1 && rm -f /tmp/jdk25.tgz
  fi
fi
say "JDK: $JDK"

# --- Ghidra ------------------------------------------------------------------------
G="$ROOT/ghidra"
HAVE_G=0; [ -x "$G/support/analyzeHeadless" ] && HAVE_G=1
if [ "$HAVE_G" = 1 ] && [ -z "$(ver_get ghidra)" ]; then ver_set ghidra "$GHIDRA_TAG"; fi   # install from before versions.txt
NEW_G=0
if [ "$UPDATE" = 1 ]; then
  # Take the latest release only with the SHA-256 that its release notes publish.
  if REL="$(latest_release NationalSecurityAgency/ghidra)"; then
    T="$(printf '%s' "$REL" | cut -f1)"; S="$(printf '%s' "$REL" | cut -f2)"
    if [ -z "$S" ]; then
      warn "no SHA-256 in the notes of $T: Ghidra stays at $(ver_get ghidra)"
    elif [ "$T" != "$(ver_get ghidra)" ]; then
      if pgrep -f "pyghidra-mcp|$G/" >/dev/null 2>&1; then
        warn "Ghidra $T is out, but Ghidra or pyghidra-mcp is running (Claude Code, Ghidra Live): next run"
      else
        GHIDRA_TAG="$T"; GHIDRA_SHA="$S"; NEW_G=1
      fi
    fi
  else
    warn "Ghidra release check failed"
  fi
fi
if [ "$HAVE_G" = 0 ] || [ "$FORCE" = 1 ] || [ "$NEW_G" = 1 ]; then
  URL="$(asset_url NationalSecurityAgency/ghidra "$GHIDRA_TAG" '\.zip$')"
  say "download $URL"
  curl -fL -o /tmp/ghidra.zip "$URL"
  echo "$GHIDRA_SHA  /tmp/ghidra.zip" | shasum -a 256 -c -
  rm -rf "$G.new" "$G.old" /tmp/ghidra-unzip && mkdir -p /tmp/ghidra-unzip
  unzip -q /tmp/ghidra.zip -d /tmp/ghidra-unzip && mv /tmp/ghidra-unzip/ghidra_* "$G.new"
  # The new copy replaces the old one only when it is complete.
  if [ -d "$G" ]; then mv "$G" "$G.old"; fi
  mv "$G.new" "$G" && rm -rf "$G.old"
  rm -rf /tmp/ghidra.zip /tmp/ghidra-unzip
  ver_set ghidra "$GHIDRA_TAG"
  say "Ghidra $GHIDRA_TAG installed"
fi
sed -i '' "s|^JAVA_HOME_OVERRIDE=.*|JAVA_HOME_OVERRIDE=$JDK|" "$G/support/launch.properties"
# The release zip ships no macOS decompiler binaries: build them once (needs Xcode CLT).
PLAT=mac_arm_64; [ "$ARCH" = x86_64 ] && PLAT=mac_x86_64
if [ ! -x "$G/Ghidra/Features/Decompiler/build/os/$PLAT/decompile" ]; then
  if xcode-select -p >/dev/null 2>&1; then
    say "building Ghidra native decompiler for $PLAT (a few minutes)"
    (cd "$G/support/gradle" && JAVA_HOME="$JDK" ./gradlew buildNatives) || warn "buildNatives failed"
  else
    warn "Xcode Command Line Tools missing: run 'xcode-select --install', then this script again"
  fi
fi
say "Ghidra: $G"

# --- Python tools ----------------------------------------------------------------------
VENV="$ROOT/venv"
[ -x "$VENV/bin/python" ] || uv venv --python 3.13 "$VENV"
# Starts re_mcp.py and asks it for an MCP initialize answer: proves that the installed
# packages still fit the server code.
check_servers() {
  RE_ENV_HOME="$ROOT" "$VENV/bin/python" -I "$ROOT/mcp_check.py" 180 -- "$VENV/bin/python" "$ROOT/re_mcp.py" \
    || { warn "re-tools check failed"; return 1; }
  "$VENV/bin/pyghidra-mcp" --help >/dev/null 2>&1 || { warn "pyghidra-mcp check failed"; return 1; }
}
PINNED=1
if [ "$UPDATE" = 1 ]; then
  # requirements.txt pins a known-good set. --update takes the newest release within the
  # same major version (0.x: same minor), because a new major (mcp 2) breaks the servers.
  "$VENV/bin/python" -I - "$ROOT/requirements.txt" > "$ROOT/requirements-latest.txt" <<'PY'
import re, sys
def cap(m):
    major, minor = int(m.group(2)), int(m.group(3))
    upper = str(major + 1) if major > 0 else "0.%d" % (minor + 1)
    return "%s>=%s.%s%s,<%s" % (m.group(1), m.group(2), m.group(3), m.group(4), upper)
for line in open(sys.argv[1]):
    sys.stdout.write(re.sub(r"^([A-Za-z0-9_.\-\[\]]+)==(\d+)\.(\d+)([^;\s#]*)", cap, line))
PY
  if ! uv pip install --python "$VENV/bin/python" --upgrade -r "$ROOT/requirements-latest.txt"; then
    warn "upgrade failed, going back to the pinned set"
  elif ! check_servers; then
    warn "newest packages break re-tools or pyghidra-mcp, going back to the pinned set"
  else
    PINNED=0
  fi
fi
[ "$PINNED" = 0 ] || uv pip install --python "$VENV/bin/python" -r "$ROOT/requirements.txt"
# Ghidra Live: let Ghidra restore its project before pyghidra-mcp opens it ("Project is Locked").
"$VENV/bin/python" -I "$ROOT/patch_pyghidra_gui.py"
if [ "$UPDATE" = 1 ]; then
  # capa rules and signatures follow the capa version that is installed now.
  CV="$("$VENV/bin/python" -c 'import capa.version as v; print(v.__version__)' 2>/dev/null || true)"
  if [ -n "$CV" ]; then CAPA_RULES_TAG="v$CV"; fi
fi
CAPA_CHANGED=0
if [ "$UPDATE" = 1 ] && [ "$(ver_get capa-rules)" != "$CAPA_RULES_TAG" ]; then CAPA_CHANGED=1; fi
if [ ! -d "$ROOT/capa-rules/nursery" ] || [ "$FORCE" = 1 ] || [ "$CAPA_CHANGED" = 1 ]; then
  rm -rf /tmp/capa-rules-unzip
  if curl -fL -o /tmp/capa-rules.zip "https://github.com/mandiant/capa-rules/archive/refs/tags/$CAPA_RULES_TAG.zip" \
     && unzip_to /tmp/capa-rules.zip /tmp/capa-rules-unzip; then
    rm -rf "$ROOT/capa-rules" && mv /tmp/capa-rules-unzip/capa-rules-* "$ROOT/capa-rules"
    ver_set capa-rules "$CAPA_RULES_TAG"
  else
    warn "capa rules skipped (download or unpack failed)"
  fi
  rm -rf /tmp/capa-rules.zip /tmp/capa-rules-unzip
fi

# capa FLIRT signatures (library detection) from the capa source archive of the same tag
if ! ls "$ROOT"/capa-sigs/*.sig >/dev/null 2>&1 || [ "$FORCE" = 1 ] || [ "$CAPA_CHANGED" = 1 ]; then
  rm -rf /tmp/capa-src && mkdir -p /tmp/capa-src
  if curl -fL -o /tmp/capa-src.zip "https://github.com/mandiant/capa/archive/refs/tags/$CAPA_RULES_TAG.zip" \
     && unzip_to /tmp/capa-src.zip /tmp/capa-src && ls -d /tmp/capa-src/capa-*/sigs >/dev/null 2>&1; then
    rm -rf "$ROOT/capa-sigs" && mv /tmp/capa-src/capa-*/sigs "$ROOT/capa-sigs"
  else
    warn "capa signatures skipped"
  fi
  rm -rf /tmp/capa-src /tmp/capa-src.zip
fi

# --- Skill "reverse-engineering" (EncidXVII, Apache-2.0), pinned to reviewed file hashes ------
SKILL_DIR="$HOME/.claude/skills/reverse-engineering"
if [ ! -f "$SKILL_DIR/SKILL.md" ] || [ "$FORCE" = 1 ] || { [ "$UPDATE" = 1 ] && [ "$(ver_get skill)" != "$SKILL_REF" ]; }; then
  BASE="https://raw.githubusercontent.com/encidxvii/claude-reverse-engineering-skill/$SKILL_REF/skills/reverse-engineering"
  rm -rf /tmp/re-skill && mkdir -p /tmp/re-skill
  ok=1
  while read -r _ f; do
    mkdir -p "/tmp/re-skill/$(dirname "$f")"
    curl -fsS -m 30 "$BASE/$f" -o "/tmp/re-skill/$f" || ok=0
  done < "$HERE/skill-manifest.txt"
  if [ "$ok" = 1 ] && (cd /tmp/re-skill && shasum -a 256 -c -s "$HERE/skill-manifest.txt"); then
    rm -rf "$SKILL_DIR" && mkdir -p "$(dirname "$SKILL_DIR")" && mv /tmp/re-skill "$SKILL_DIR"
    ver_set skill "$SKILL_REF"
    say "skill reverse-engineering -> $SKILL_DIR"
  else
    warn "skill files missing or changed upstream, skill skipped"
  fi
  rm -rf /tmp/re-skill
fi

# --- Detect It Easy and ImHex apps, r2mcp (all optional) -----------------------------
# Both apps come straight from their GitHub releases (the Homebrew ImHex cask fails
# Gatekeeper). Downloaded with curl, they carry no quarantine flag.
if [ "$GUI" = 1 ]; then
  DIE_APP="$ROOT/apps/die.app"
  if want_app die "$DIE_APP/Contents/MacOS/diec" horsicq/DIE-engine; then
    DMG="$(asset_url horsicq/DIE-engine latest "mac_${ARCH}.*\\.dmg\$" || true)"
    if [ -n "$DMG" ] && install_dmg_app "$DMG" "$DIE_APP"; then
      ver_set die "${APP_TAG:-$(latest_release horsicq/DIE-engine | cut -f1 || true)}"
      say "Detect It Easy app -> $DIE_APP"
    else
      warn "Detect It Easy app skipped (re-tools then has no DIE scan on Apple Silicon)"
    fi
  else
    register_app "$DIE_APP"   # repairs a copy made by older versions of this script
  fi
  IMHEX_APP="$ROOT/apps/ImHex.app"
  if want_app imhex "$IMHEX_APP" WerWolv/ImHex; then
    DMG="$(asset_url WerWolv/ImHex latest "macOS-${ARCH}\\.dmg\$" || true)"
    if [ -n "$DMG" ] && install_dmg_app "$DMG" "$IMHEX_APP"; then
      ver_set imhex "${APP_TAG:-$(latest_release WerWolv/ImHex | cut -f1 || true)}"
      say "ImHex app -> $IMHEX_APP"
    else
      warn "ImHex skipped"
    fi
  fi
fi
if [ "$UPDATE" = 1 ] || ! command -v r2mcp >/dev/null; then
  r2pm -Uci r2mcp || warn "r2mcp skipped (radare2 MCP server)"
fi

# --- Claude Code MCP servers -------------------------------------------------------------
add_mcp() {  # name keep-if-contains args...
  # An existing entry is kept unless --force, or unless it lacks the given text
  # (e.g. an old "ghidra" entry that still calls pyghidra-mcp without the wrapper).
  local name="$1" expect="$2" cur; shift 2
  cur="$(claude mcp get "$name" 2>/dev/null || true)"
  if [ -n "$cur" ] && [ "$FORCE" = 0 ] && [[ "$cur" == *"$expect"* ]]; then
    say "MCP '$name' already registered, kept"; return
  fi
  claude mcp remove -s user "$name" >/dev/null 2>&1 || true
  claude mcp add -s user "$name" "$@"
}
if command -v claude >/dev/null; then
  add_mcp re-tools re_mcp.py -e RE_ENV_HOME="$ROOT" -e GHIDRA_INSTALL_DIR="$G" -- "$VENV/bin/python" "$ROOT/re_mcp.py"
  # ghidra_mcp.py picks a project no other Claude session holds, see the file header.
  add_mcp ghidra ghidra_mcp.py -e GHIDRA_INSTALL_DIR="$G" -e JAVA_HOME="$JDK" -- "$VENV/bin/python" "$ROOT/ghidra_mcp.py" --project-path "$ROOT/ghidra-projects"
  add_mcp ghidra-live 8765 --transport http http://127.0.0.1:8765/mcp
  R2MCP="$(command -v r2mcp || ls "$HOME"/.local/share/radare2/prefix/bin/r2mcp 2>/dev/null || true)"
  [ -n "$R2MCP" ] && add_mcp radare2 r2mcp -- "$R2MCP"
else
  warn "claude CLI not found: install Claude Code, then run this script again to register the MCP servers"
fi

# --- Live-mode launchers on the desktop ------------------------------------------------
# Both set their window title; the log window also records its tty so re-focus.sh can
# raise exactly that Terminal tab.
cat > "$HOME/Desktop/Ghidra Live (Claude).command" <<EOF
#!/bin/bash
printf '\033]0;Ghidra Live (Claude)\007'
export GHIDRA_INSTALL_DIR="$G" JAVA_HOME="$JDK"
# Ghidra Live already up (tool container re_gui.py, or another launcher window) holds port
# 8765: say so instead of starting a second one that dies with "address already in use".
if [ -f "$ROOT/re_gui.py" ]; then
  "$VENV/bin/python" "$ROOT/re_gui.py" host-check --ask
  if [ \$? = 3 ]; then echo; read -r -p "Enter schließt das Fenster " _; exit 0; fi
fi
echo 'Ghidra opens in a moment. Claude connects via the MCP server "ghidra-live".'
"$VENV/bin/pyghidra-mcp" --gui -t streamable-http -p 8765 --project-path "$ROOT/ghidra-live" --project-name Live
EOF
cat > "$HOME/Desktop/Claude RE-Protokoll.command" <<EOF
#!/bin/bash
printf '\033]0;Claude RE-Protokoll\007'
tty > "$ROOT/.log-tty"; trap 'rm -f "$ROOT/.log-tty"' EXIT
touch "$ROOT/claude-live.log"; tail -n 40 -f "$ROOT/claude-live.log"
EOF
cat > "$HOME/Desktop/RE Start (Claude).command" <<EOF
#!/bin/bash
printf '\033]0;RE Start (Claude)\007'
# Checks and starts the whole suite (Docker, ARTEX, launcher, re-tools, Ghidra Live, log
# window), then asks for a file or URL to analyse and the task settings.
"$VENV/bin/python" "$ROOT/re_start.py"
EOF
# ARTEX mode switch: per Anthropic API (ARTEX's own agents, key asked the first time) or per
# Claude Code (artex-claude launcher, the default). Same build, data and port; artex.sh --no-update.
cat > "$HOME/Desktop/ARTEX per API.command" <<EOF
#!/bin/bash
printf '\033]0;ARTEX per API\007'
# Starts ARTEX "normally": its own agents call the Anthropic API with your API key (asked
# the first time, stored in $ROOT/artex-claude/anthropic-api-key). The Claude Code launcher
# stops. Back: "ARTEX per Claude Code". New key: bash "$HERE/artex.sh" --api --new-api-key
bash "$HERE/artex.sh" --api --no-update && open http://localhost:8787
echo; read -r -p "Enter schließt das Fenster " _
EOF
cat > "$HOME/Desktop/ARTEX per DeepSeek.command" <<EOF
#!/bin/bash
printf '\033]0;ARTEX per DeepSeek\007'
# Starts ARTEX "normally" with DeepSeek V4.1 Flash through AI/ML API: asks for the AI/ML API
# key the first time (stored in $ROOT/artex-claude/aimlapi-api-key), creates the "AI/ML API"
# profiles. The Claude Code launcher stops. Back: "ARTEX per Claude Code".
# New key: bash "$HERE/artex.sh" --aimlapi --new-api-key
bash "$HERE/artex.sh" --aimlapi --no-update && open http://localhost:8787
echo; read -r -p "Enter schließt das Fenster " _
EOF
cat > "$HOME/Desktop/ARTEX per Claude Code.command" <<EOF
#!/bin/bash
printf '\033]0;ARTEX per Claude Code\007'
# Switches ARTEX back to artex-claude: the launcher runs every agent on Claude Code.
bash "$HERE/artex.sh" --engine claude --no-update && open http://localhost:8787
echo; read -r -p "Enter schließt das Fenster " _
EOF
chmod +x "$HOME/Desktop/Ghidra Live (Claude).command" "$HOME/Desktop/Claude RE-Protokoll.command" "$HOME/Desktop/RE Start (Claude).command" \
  "$HOME/Desktop/ARTEX per API.command" "$HOME/Desktop/ARTEX per DeepSeek.command" \
  "$HOME/Desktop/ARTEX per Claude Code.command"

# --- Claude Code hooks: bring the window Claude works in to the front ---------------------
# PreToolUse hooks in ~/.claude/settings.json (user scope). Entries of an earlier run are
# replaced, everything else in the file is kept; a backup goes next to it.
# PostToolUse hook ghidra_follow.py: after a Ghidra Live call on a function or address the
# CodeBrowser jumps there, so you see what the agent reads (off: touch $ROOT/follow-off).
SETTINGS="$HOME/.claude/settings.json"
mkdir -p "$HOME/.claude"
[ -f "$SETTINGS" ] && cp "$SETTINGS" "$SETTINGS.re-env.bak"
if "$VENV/bin/python" - "$SETTINGS" "$ROOT/re-focus.sh" "$VENV/bin/python" "$ROOT/ghidra_follow.py" <<'PY'
import json, sys
from pathlib import Path
path, script, py, follow = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
data = json.loads(path.read_text() or "{}") if path.exists() else {}
pre = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
pre[:] = [e for e in pre if not any("re-focus.sh" in h.get("command", "") for h in e.get("hooks", []))]
for matcher, target in (("mcp__ghidra-live__.*", "ghidra"), ("mcp__re-tools__.*", "log")):
    pre.append({"matcher": matcher, "hooks": [
        {"type": "command", "command": f'bash "{script}" --auto {target}', "timeout": 5}]})
pre[:] = [e for e in pre if not any("workspace.py" in h.get("command", "") for h in e.get("hooks", []))]
# a hexdump Claude reads opens in ImHex with those bytes selected
pre.append({"matcher": "mcp__re-tools__hexdump", "hooks": [
    {"type": "command", "command": f'"{py}" "{Path(follow).parent / "workspace.py"}" hook', "timeout": 60}]})
post = data["hooks"].setdefault("PostToolUse", [])
post[:] = [e for e in post if not any("ghidra_follow.py" in h.get("command", "") for h in e.get("hooks", []))]
post.append({"matcher": "mcp__ghidra-live__.*|mcp__re-tools__radare2", "hooks": [
    {"type": "command", "command": f'"{py}" "{follow}" hook', "timeout": 10}]})
path.write_text(json.dumps(data, indent=2) + "\n")
PY
then
  say "focus hooks -> $SETTINGS (turn off: touch $ROOT/focus-off)"
else
  warn "focus hooks skipped: $SETTINGS is not valid JSON"
fi

# --- Kontrollzentrale: the desktop app around the whole suite ------------------------------
# Built on this Mac (no quarantine flag, no Gatekeeper dialog) into ~/Applications, link on the
# desktop. Rebuilt only when its sources changed (stamp ~/re-env/versions-kontrollzentrale.txt).
if [ "$GUI" = 1 ]; then
  RE_ENV_HOME="$ROOT" bash "$HERE/kontrollzentrale/install-macos.sh" || warn "Kontrollzentrale not built (see above)"
fi

# --- Global Claude Code instructions: every project knows this environment ----------------
# claude_md.py writes claude-global.md into ~/.claude/CLAUDE.md between re-env markers (the
# rest of the file stays; backup CLAUDE.md.re-env.bak). Off: touch $ROOT/claude-md-off.
cp "$HERE/claude_md.py" "$HERE/claude-global.md" "$ROOT/"
RE_ENV_HOME="$ROOT" "$VENV/bin/python" -I "$ROOT/claude_md.py" "$ROOT/claude-global.md" || warn "global CLAUDE.md not updated"

say "done. Root: $ROOT"
say "Restart Claude Code so it loads the MCP servers (check with: claude mcp list)."
