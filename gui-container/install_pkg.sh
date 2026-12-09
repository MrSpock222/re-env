#!/bin/bash
# install_pkg.sh FILE BIN: a downloaded .deb (apt resolves its libraries) or an AppImage
# (unpacked to /opt/BIN, BIN on PATH). The asset name is in FILE.name (fetch_release.py).
set -euo pipefail
f="$1"; bin="$2"; name="$(cat "$f.name")"
case "$name" in
  *.deb)
    cp "$f" "/tmp/$name"
    apt-get update
    apt-get install -y --no-install-recommends "/tmp/$name"
    rm -rf "/tmp/$name" /var/lib/apt/lists/* ;;
  *.AppImage)
    chmod +x "$f"
    (cd /tmp && "$f" --appimage-extract >/dev/null)
    rm -rf "/opt/$bin" && mv /tmp/squashfs-root "/opt/$bin"
    ln -sf "/opt/$bin/AppRun" "/usr/local/bin/$bin" ;;
  *) echo "unknown package $name"; exit 1 ;;
esac
rm -f "$f" "$f.name"
command -v "$bin" || ls /usr/bin | grep -i "$bin" || true
