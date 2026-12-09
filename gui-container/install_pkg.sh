#!/bin/bash
# install_pkg.sh URL BIN: download a .deb (apt resolves its libraries) or an AppImage
# (unpacked to /opt/BIN, BIN on PATH). re_gui.py picked the URL from the GitHub release.
set -euo pipefail
url="$1"; bin="$2"; name="${url##*/}"
curl -fsSL --retry 3 -o "/tmp/$name" "$url"
case "$name" in
  *.deb)
    apt-get update
    apt-get install -y --no-install-recommends "/tmp/$name"
    rm -rf /var/lib/apt/lists/* ;;
  *.AppImage)
    chmod +x "/tmp/$name"
    (cd /tmp && "/tmp/$name" --appimage-extract >/dev/null)
    rm -rf "/opt/$bin" && mv /tmp/squashfs-root "/opt/$bin"
    chmod -R a+rX "/opt/$bin"   # unpacked as 0700: the container runs as your user id, not root
    # a small launcher, not a symlink: AppRun finds its hooks next to its own path ($0)
    printf '#!/bin/sh\nexec /opt/%s/AppRun "$@"\n' "$bin" > "/usr/local/bin/$bin"
    chmod 755 "/usr/local/bin/$bin" ;;
  *) echo "unknown package $name"; exit 1 ;;
esac
rm -f "/tmp/$name"
exe="$(command -v "$bin" || true)"
echo "installed: ${exe:-$bin not on PATH}"
# a library the package forgot shows up here, not only when the tool fails to start
if [ -n "$exe" ] && file -L "$exe" | grep -q ELF; then
  missing="$(ldd "$(readlink -f "$exe")" | grep 'not found' || true)"
  [ -n "$missing" ] && echo "MISSING LIBRARIES for $bin:" && echo "$missing"
fi
true
