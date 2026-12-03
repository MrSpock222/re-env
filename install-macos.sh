#!/bin/bash
# Reverse-engineering toolbox for Claude Code on macOS (Apple Silicon or Intel).
# Installs into ~/re-env (idempotent, no sudo):
#   - Homebrew packages: uv, radare2, yara, binwalk, upx (+ ImHex app unless --no-gui)
#   - Microsoft OpenJDK 25 (or an installed JDK 25), Ghidra 12.2 (official zip, SHA-256
#     checked, decompiler built for this Mac), pyghidra-mcp
#   - Python venv: Detect It Easy, capa (+ rules), FLOSS, YARA, LIEF, r2pipe, Frida
#   - Detect It Easy app, r2mcp (radare2's own MCP server)
# Registers the Claude Code MCP servers "re-tools", "ghidra", "ghidra-live" (and "radare2"
# when r2mcp built) and puts two launchers on the desktop:
#   "Ghidra Live (Claude).command"   Ghidra window that Claude drives over MCP (live mode)
#   "Claude RE-Protokoll.command"    live log of every re-tools call
# Usage: bash install-macos.sh [--no-gui] [--force]
set -euo pipefail

ROOT="${RE_ENV_HOME:-$HOME/re-env}"
GHIDRA_TAG="Ghidra_12.2_build"
GHIDRA_SHA="2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67"
CAPA_RULES_TAG="v10.0.0"   # matches flare-capa in requirements.txt
HERE="$(cd "$(dirname "$0")" && pwd)"
GUI=1; FORCE=0
for a in "$@"; do
  case "$a" in --no-gui) GUI=0 ;; --force) FORCE=1 ;; *) echo "unknown option $a"; exit 2 ;; esac
done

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

if ! command -v brew >/dev/null; then
  echo "Homebrew is missing. Install it first (asks for your password):"
  echo '  /bin/bash -c "$(curl -fsSL https://raw.githubusercontent.com/Homebrew/install/HEAD/install.sh)"'
  exit 1
fi
mkdir -p "$ROOT" "$ROOT/apps" "$ROOT/ghidra-projects" "$ROOT/ghidra-live"
cp "$HERE/re_mcp.py" "$HERE/requirements.txt" "$ROOT/"

say "Homebrew packages"
brew install uv radare2 yara binwalk upx
[ "$GUI" = 1 ] && { brew install --cask imhex || warn "ImHex skipped"; }

# --- JDK 25 ----------------------------------------------------------------------
JDK="$(/usr/libexec/java_home -F -v 25 2>/dev/null || true)"   # -F: no fallback to other versions
if [ -z "$JDK" ]; then
  JDK="$ROOT/jdk/Contents/Home"
  if [ ! -x "$JDK/bin/java" ]; then
    ARCH=aarch64; [ "$(uname -m)" = x86_64 ] && ARCH=x64
    say "download Microsoft OpenJDK 25 ($ARCH)"
    curl -fL -o /tmp/jdk25.tgz "https://aka.ms/download-jdk/microsoft-jdk-25-macos-$ARCH.tar.gz"
    rm -rf "$ROOT/jdk" && mkdir -p "$ROOT/jdk"
    tar xzf /tmp/jdk25.tgz -C "$ROOT/jdk" --strip-components=1 && rm -f /tmp/jdk25.tgz
  fi
fi
say "JDK: $JDK"

# --- Ghidra ------------------------------------------------------------------------
G="$ROOT/ghidra"
if [ ! -x "$G/support/analyzeHeadless" ] || [ "$FORCE" = 1 ]; then
  URL="$(asset_url NationalSecurityAgency/ghidra "$GHIDRA_TAG" '\.zip$')"
  say "download $URL"
  curl -fL -o /tmp/ghidra.zip "$URL"
  echo "$GHIDRA_SHA  /tmp/ghidra.zip" | shasum -a 256 -c -
  rm -rf "$G" /tmp/ghidra-unzip && mkdir -p /tmp/ghidra-unzip
  unzip -q /tmp/ghidra.zip -d /tmp/ghidra-unzip && mv /tmp/ghidra-unzip/ghidra_* "$G"
  rm -rf /tmp/ghidra.zip /tmp/ghidra-unzip
fi
sed -i '' "s|^JAVA_HOME_OVERRIDE=.*|JAVA_HOME_OVERRIDE=$JDK|" "$G/support/launch.properties"
# The release zip ships no macOS decompiler binaries: build them once (needs Xcode CLT).
PLAT=mac_arm_64; [ "$(uname -m)" = x86_64 ] && PLAT=mac_x86_64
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
uv pip install --python "$VENV/bin/python" -r "$ROOT/requirements.txt"
if [ ! -d "$ROOT/capa-rules/nursery" ] || [ "$FORCE" = 1 ]; then
  curl -fL -o /tmp/capa-rules.zip "https://github.com/mandiant/capa-rules/archive/refs/tags/$CAPA_RULES_TAG.zip"
  rm -rf "$ROOT/capa-rules" /tmp/capa-rules-unzip && mkdir -p /tmp/capa-rules-unzip
  unzip -q /tmp/capa-rules.zip -d /tmp/capa-rules-unzip && mv /tmp/capa-rules-unzip/capa-rules-* "$ROOT/capa-rules"
  rm -rf /tmp/capa-rules.zip /tmp/capa-rules-unzip
fi

# capa FLIRT signatures (library detection) from the capa source archive of the same tag
if ! ls "$ROOT"/capa-sigs/*.sig >/dev/null 2>&1 || [ "$FORCE" = 1 ]; then
  rm -rf /tmp/capa-src && mkdir -p /tmp/capa-src
  if curl -fL -o /tmp/capa-src.zip "https://github.com/mandiant/capa/archive/refs/tags/$CAPA_RULES_TAG.zip" \
     && unzip -q /tmp/capa-src.zip 'capa-*/sigs/*' -d /tmp/capa-src; then
    rm -rf "$ROOT/capa-sigs" && mv /tmp/capa-src/capa-*/sigs "$ROOT/capa-sigs"
  else
    warn "capa signatures skipped"
  fi
  rm -rf /tmp/capa-src /tmp/capa-src.zip
fi

# --- Skill "reverse-engineering" (EncidXVII, Apache-2.0), pinned to reviewed file hashes ------
SKILL_DIR="$HOME/.claude/skills/reverse-engineering"
if [ ! -f "$SKILL_DIR/SKILL.md" ] || [ "$FORCE" = 1 ]; then
  BASE=https://raw.githubusercontent.com/encidxvii/claude-reverse-engineering-skill/main/skills/reverse-engineering
  rm -rf /tmp/re-skill && mkdir -p /tmp/re-skill
  ok=1
  while read -r _ f; do
    mkdir -p "/tmp/re-skill/$(dirname "$f")"
    curl -fsS -m 30 "$BASE/$f" -o "/tmp/re-skill/$f" || ok=0
  done < "$HERE/skill-manifest.txt"
  if [ "$ok" = 1 ] && (cd /tmp/re-skill && shasum -a 256 -c -s "$HERE/skill-manifest.txt"); then
    rm -rf "$SKILL_DIR" && mkdir -p "$(dirname "$SKILL_DIR")" && mv /tmp/re-skill "$SKILL_DIR"
    say "skill reverse-engineering -> $SKILL_DIR"
  else
    warn "skill files missing or changed upstream, skill skipped"
  fi
  rm -rf /tmp/re-skill
fi

# --- Detect It Easy app and r2mcp (both optional) -------------------------------------
if [ "$GUI" = 1 ] && ! ls -d "$ROOT"/apps/*.app >/dev/null 2>&1; then
  DMG="$(asset_url horsicq/DIE-engine latest 'mac.*\.dmg$' || true)"
  MNT=""
  if [ -n "$DMG" ] && curl -fL -o /tmp/die.dmg "$DMG" \
     && MNT="$(hdiutil attach -nobrowse -readonly /tmp/die.dmg | awk -F'\t' '/\/Volumes\//{print $NF}' | tail -1)" \
     && [ -n "$MNT" ] && cp -R "$MNT"/*.app "$ROOT/apps/"; then
    say "Detect It Easy app -> $ROOT/apps"
  else
    warn "Detect It Easy app skipped (the die-python engine is installed anyway)"
  fi
  [ -n "$MNT" ] && { hdiutil detach -quiet "$MNT" || true; }
  rm -f /tmp/die.dmg
fi
command -v r2mcp >/dev/null || r2pm -Uci r2mcp || warn "r2mcp skipped (radare2 MCP server)"

# --- Claude Code MCP servers -------------------------------------------------------------
add_mcp() {  # name args...
  local name="$1"; shift
  if claude mcp get "$name" >/dev/null 2>&1 && [ "$FORCE" = 0 ]; then say "MCP '$name' already registered, kept"; return; fi
  claude mcp remove -s user "$name" >/dev/null 2>&1 || true
  claude mcp add -s user "$name" "$@"
}
if command -v claude >/dev/null; then
  add_mcp re-tools -e RE_ENV_HOME="$ROOT" -e GHIDRA_INSTALL_DIR="$G" -- "$VENV/bin/python" "$ROOT/re_mcp.py"
  add_mcp ghidra -e GHIDRA_INSTALL_DIR="$G" -e JAVA_HOME="$JDK" -- "$VENV/bin/pyghidra-mcp" --project-path "$ROOT/ghidra-projects"
  add_mcp ghidra-live --transport http http://127.0.0.1:8765/mcp
  R2MCP="$(command -v r2mcp || ls "$HOME"/.local/share/radare2/prefix/bin/r2mcp 2>/dev/null || true)"
  [ -n "$R2MCP" ] && add_mcp radare2 -- "$R2MCP"
else
  warn "claude CLI not found: install Claude Code, then run this script again to register the MCP servers"
fi

# --- Live-mode launchers on the desktop ------------------------------------------------
cat > "$HOME/Desktop/Ghidra Live (Claude).command" <<EOF
#!/bin/bash
export GHIDRA_INSTALL_DIR="$G" JAVA_HOME="$JDK"
echo 'Ghidra opens in a moment. Claude connects via the MCP server "ghidra-live".'
"$VENV/bin/pyghidra-mcp" --gui -t streamable-http -p 8765 --project-path "$ROOT/ghidra-live" --project-name Live
EOF
cat > "$HOME/Desktop/Claude RE-Protokoll.command" <<EOF
#!/bin/bash
touch "$ROOT/claude-live.log"; tail -n 40 -f "$ROOT/claude-live.log"
EOF
chmod +x "$HOME/Desktop/Ghidra Live (Claude).command" "$HOME/Desktop/Claude RE-Protokoll.command"

say "done. Root: $ROOT"
say "Restart Claude Code so it loads the MCP servers (check with: claude mcp list)."
