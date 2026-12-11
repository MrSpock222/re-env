# Builds vulnvault on Windows into .\build (needs Docker Desktop):
#   vulnvault-windows-x86_64.exe, vulnvault-linux-x86_64, vulnvault-linux-arm64
# Then checks the Windows build with the known exploit.
# Usage: powershell -ExecutionPolicy Bypass -File build.ps1
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
New-Item -ItemType Directory -Force build | Out-Null
$src = (Get-Location).Path

foreach ($arch in @("amd64", "arm64")) {
    if ($arch -eq "amd64") {
        $pkgs = "gcc gcc-mingw-w64-x86-64"
        $cmd = "gcc -O0 -static -o build/vulnvault-linux-x86_64 vulnvault.c && x86_64-w64-mingw32-gcc -O0 -static -o build/vulnvault-windows-x86_64.exe vulnvault.c"
    } else {
        $pkgs = "gcc libc6-dev"
        $cmd = "gcc -O0 -static -o build/vulnvault-linux-arm64 vulnvault.c"
    }
    docker run --rm --platform "linux/$arch" -v "${src}:/src" -w /src debian:bookworm-slim sh -c "apt-get update -qq >/dev/null && apt-get install -y -qq $pkgs >/dev/null && $cmd"
    if ($LASTEXITCODE -ne 0) { throw "docker build for $arch failed" }
}
Get-ChildItem build | ForEach-Object { "built build\$($_.Name)" }

$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } else { "py" }
& $py check_exploit.py --all build
exit $LASTEXITCODE
