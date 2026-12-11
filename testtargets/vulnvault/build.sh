#!/usr/bin/env bash
# Builds vulnvault for every platform into ./build:
#   vulnvault-macos            (macOS universal, only when run on a Mac)
#   vulnvault-linux-arm64      (static ELF; runs in ARTEX' sandbox on Apple Silicon)
#   vulnvault-linux-x86_64     (static ELF; runs in ARTEX' sandbox on a PC)
#   vulnvault-windows-x86_64.exe
# The Linux and Windows builds use Docker (no local cross compiler needed).
# Usage: bash build.sh [--no-docker]
set -euo pipefail
cd "$(dirname "$0")"
mkdir -p build

if [ "$(uname -s)" = "Darwin" ]; then
    clang -O0 -arch arm64 -arch x86_64 -o build/vulnvault-macos vulnvault.c
    echo "built build/vulnvault-macos"
fi

if [ "${1:-}" != "--no-docker" ]; then
    export MSYS_NO_PATHCONV=1
    for arch in arm64 amd64; do
        out=$([ "$arch" = amd64 ] && echo x86_64 || echo arm64)
        extra=""
        if [ "$arch" = amd64 ]; then
            extra="&& x86_64-w64-mingw32-gcc -O0 -static -o build/vulnvault-windows-x86_64.exe vulnvault.c"
            pkgs="gcc gcc-mingw-w64-x86-64"
        else
            pkgs="gcc libc6-dev"
        fi
        docker run --rm --platform "linux/$arch" -v "$PWD:/src" -w /src debian:bookworm-slim sh -c \
            "apt-get update -qq >/dev/null && apt-get install -y -qq $pkgs >/dev/null \
             && gcc -O0 -static -o build/vulnvault-linux-$out vulnvault.c $extra"
        echo "built build/vulnvault-linux-$out"
    done
    echo "built build/vulnvault-windows-x86_64.exe"
fi

python3 check_exploit.py --all build
