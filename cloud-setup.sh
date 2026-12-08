#!/bin/bash
# Reverse-engineering toolbox for Claude cloud sessions (Ubuntu 24.04, run as root, no repo needed).
# Ghidra 12.2 + MCP server "ghidra", Detect It Easy (diec), capa, FLOSS, YARA, LIEF, radare2, binwalk,
# UPX, gdb, Frida, and the "reverse-engineering" skill (EncidXVII, Apache-2.0, pinned by SHA-256).
# Idempotent; a failing step is logged and never blocks the session.
set -u
log() { echo "[re-env] $*"; }
export DEBIAN_FRONTEND=noninteractive
J=/usr/lib/jvm/java-25-openjdk-amd64
apt-get update -qq || true
apt-get install -y -qq --no-install-recommends openjdk-25-jdk-headless radare2 binwalk yara upx-ucl \
  p7zip-full binutils file gdb xxd strace ltrace squashfs-tools wabt qemu-user >/dev/null || log "apt install failed"
# Ghidra 12.2: GitHub release downloads are blocked here, so take the pinned Docker Hub layer of
# blacktop/ghidra:12.2.0. Checked 2026-12-03: every file it shares with the official
# ghidra_12.2_PUBLIC_20261016.zip is byte-identical; build/ and .gradle leftovers are skipped.
L=641946f9dbbbd4a37dccbe50826e9a4130824a12c20a150115cc91edc6940612
if [ ! -x /opt/ghidra/support/analyzeHeadless ]; then
  T=$(curl -fsS "https://auth.docker.io/token?service=registry.docker.io&scope=repository:blacktop/ghidra:pull" \
    | python3 -c 'import sys,json;print(json.load(sys.stdin)["token"])')
  curl -fsSL -H "Authorization: Bearer $T" -o /tmp/ghidra.tgz \
    "https://registry-1.docker.io/v2/blacktop/ghidra/blobs/sha256:$L" || log "Ghidra download failed"
  if echo "$L  /tmp/ghidra.tgz" | sha256sum -c --quiet; then
    rm -rf /opt/ghidra_12.2_PUBLIC && mkdir -p /opt/ghidra_12.2_PUBLIC
    tar xzf /tmp/ghidra.tgz -C /opt/ghidra_12.2_PUBLIC --strip-components=1 --exclude=build --exclude=.gradle
    ln -sfn /opt/ghidra_12.2_PUBLIC /opt/ghidra
  else
    log "Ghidra checksum mismatch, skipped"
  fi
  rm -f /tmp/ghidra.tgz
fi
[ -f /opt/ghidra/support/launch.properties ] && \
  sed -i "s|^JAVA_HOME_OVERRIDE=.*|JAVA_HOME_OVERRIDE=$J|" /opt/ghidra/support/launch.properties
# Python tools in one venv, linked into /usr/local/bin.
if [ ! -x /opt/re-env/bin/pyghidra-mcp ]; then
  python3 -m venv /opt/re-env
  /opt/re-env/bin/pip install -q pyghidra-mcp==0.3.0 "mcp[cli]==1.30.0" die-python==0.5.0 flare-capa==10.0.0 \
    flare-floss==3.2.0 yara-python==4.5.4 lief==1.0.0 pefile==2024.8.26 r2pipe==2.1.0 capstone==5.0.9 \
    frida-tools==14.13.2 || log "pip install failed"
fi
for b in capa floss frida frida-ps frida-trace pyghidra-mcp; do ln -sf "/opt/re-env/bin/$b" "/usr/local/bin/$b"; done
cat > /usr/local/bin/diec <<'EOF'
#!/opt/re-env/bin/python
"""Detect It Easy (deep + heuristic scan) for each file argument."""
import sys, die
F = die.ScanFlags
for p in sys.argv[1:]:
    print(p); print(die.scan_file(p, F.DEEP_SCAN | F.HEURISTIC_SCAN, str(die.database_path)))
EOF
chmod +x /usr/local/bin/diec
mkdir -p /opt/re-env/capa-sigs  # empty dir: pip capa ships no FLIRT sigs, PE scans need "-s <dir>"
# Skill "reverse-engineering" from EncidXVII/claude-reverse-engineering-skill (v2.2.10, reviewed
# 2026-12-08). Installed only if every file matches the reviewed SHA-256.
R=https://raw.githubusercontent.com/encidxvii/claude-reverse-engineering-skill/c0bc5ddbca265ce82b13404fd21d91f621ee1fc7/skills/reverse-engineering
S=/root/.claude/skills/reverse-engineering
if [ ! -f "$S/SKILL.md" ] && rm -rf /tmp/re-skill && mkdir -p /tmp/re-skill && cd /tmp/re-skill; then
  cat > manifest <<'EOF'
26d8392bd16707db06978d01ca6a4279f9e193096bdd612cc95136955b8ce6f2  SKILL.md
e82b0711ae74a41e31ab7846fc255f051e218ec004aa9dd523dfc1ad243c9bd4  assets/findings-template.md
b2ae79b84fd842c5609d9252b0e6c41a3a902f70bf84439e566ce6771cd7c37c  references/android.md
6a433b9d5f02a11a472e2b2567c2aed87e043997b6db5169b0c2d89b4b36dc54  references/diffing.md
a426b8e83b52b6e181cfc91fd9b7dcf30b9740e1b6e32ec170f184d90e7eea74  references/dynamic-analysis.md
ff587f33dc652649f3beff0e4acac76443f14694b6c1afd434dc4fe317afacff  references/firmware-embedded.md
d4b48e716153997ee44f88802e62d42a15e95046d86d23a38cf182cd60143b39  references/frameworks-packagers.md
4c2eb89ee545a3baddc74ff8b4b78c01a430be8b8f4369b20701a5ce1de0333d  references/ios.md
0f20ea59e4ba5ecfc83d8a01f75427b58f439097695f8d1dbf0d08673cc4593c  references/js-electron-wasm.md
ae04db0899317ec87a88d2d0ef8ef8b0aec78529385b17cbe9679f01577ae3b7  references/malware-analysis.md
6f40e5d07dd060d156bc9aadae623e98ca33b09c8f03608a5f3fdfc21a11b4b3  references/managed-bytecode.md
25285ce12bee715292995bffa13b0c5fbbd7dc80f0ac93df341d2e29597d590d  references/mcp-servers.md
56decac116ea4c136264c7b235575a243959ce9353c0ae453ea9a9a6e8b00e2e  references/native-binaries.md
8dd81d564deea19a66ea4bda096363c88cca381e79da4881752c6a9f1ee062d6  references/tools.md
11d3e379e22f1042d7663c2898d692f6885dae096e8e0173795af26e9a9671bb  references/web-apis-protocols.md
61a73d8854668e80170e44752edc5d06dd090576eaef8af731c036897469a153  references/workflow.md
1fb06e4e7e574956b237d552843f9ee4773e5079d9c43c91ee685222d003db89  scripts/app_inspect.py
4678581a30c232c653a0451b0449b36608ffe2eb4d819d3fa7c682a75013ffc7  scripts/check_tools.py
b2e06d3a224e8b8d575d34600d679459ba800eda5c3d4bb9da7038e6fa92458a  scripts/extract_endpoints.py
35831d49fb04437c59dca912403e2bc175a105ce4a99ef3511f0cd48f0b20768  scripts/ghidra/DecompileExport.java
8167fd7f118d5236f67bd114b7fe8091c350129a878358bd458a6412a9a986ba  scripts/ghidra/decompile_export.py
f83663a8954b3af930fdd14518673f514aaf8fc4f17444e0204fdccd2380fdda  scripts/triage.py
EOF
  ok=1
  while read -r _ f; do
    mkdir -p "$(dirname "$f")"; curl -fsS -m 30 "$R/$f" -o "$f" || ok=0
  done < manifest
  if [ $ok = 1 ] && sha256sum -c --quiet manifest; then
    rm manifest && rm -rf "$S" && mkdir -p "$(dirname $S)" && cp -r /tmp/re-skill "$S"
  else
    log "skill files missing or changed upstream, skill skipped"
  fi
  cd / && rm -rf /tmp/re-skill
fi
# MCP server for Claude Code (user scope).
mkdir -p /tmp/ghidra-mcp
claude mcp remove -s user ghidra >/dev/null 2>&1 || true
claude mcp add -s user ghidra -e GHIDRA_INSTALL_DIR=/opt/ghidra -e JAVA_HOME=$J \
  -- /opt/re-env/bin/pyghidra-mcp --project-path /tmp/ghidra-mcp || log "mcp add ghidra failed"
log "done: /opt/ghidra, /opt/re-env, skill reverse-engineering, MCP server ghidra"
exit 0
