<#
.SYNOPSIS
  Installs or updates ARTEX (github.com/BaaRai/ARTEX, AGPL-3.0) on Windows with Docker Desktop.

.DESCRIPTION
  ARTEX is a self-hosted AI penetration-testing console. This script:
    - clones the repository into $Root\artex (or fetches it) and checks out the latest
      release tag, so the Compose files match the images
    - writes .env once (random PostgreSQL password and runner token), never overwrites it
    - pins ARTEX_IMAGE_TAG to that release and runs the prebuilt GHCR images with the
      Docker Desktop overlay (named volumes, so the agent isolation self-test passes)
    - waits for http://127.0.0.1:8787/api/health and prints the one-time setup token
  The console binds 127.0.0.1 only. Running it again updates to the newest release.
  It also registers the Claude Code MCP server "artex" (artex_mcp.py), so Claude Code can
  drive ARTEX. -ConnectClaude asks once for the console password (hidden input), checks it
  and stores it for that server in $Root\artex\.claude-mcp, readable by you only.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File artex.ps1
  powershell -ExecutionPolicy Bypass -File artex.ps1 -ConnectClaude
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Tag v0.7.1
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Stop
#>
param(
  [string]$Root = "$HOME\re-env",
  [string]$Tag = '',
  [switch]$Stop,
  [switch]$ConnectClaude
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$Repo = 'https://github.com/BaaRai/ARTEX.git'
$Dir = Join-Path $Root 'artex'
$ComposeArgs = @('compose', '-f', 'docker-compose.ghcr.yml', '-f', 'docker-compose.desktop.yml')

function Say($msg) { Write-Host "[artex] $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[artex] $msg" -ForegroundColor Yellow }

# Native commands: PowerShell 5.1 turns their stderr into errors under 'Stop'.
function Invoke-Native([string]$Exe, [string[]]$CmdArgs) {
  $ErrorActionPreference = 'Continue'
  & $Exe @CmdArgs 2>&1 | ForEach-Object { "$_" }
  if ($LASTEXITCODE -ne 0) { throw "$Exe $($CmdArgs -join ' ') failed ($LASTEXITCODE)" }
}

function New-Secret([int]$Bytes) {
  $b = New-Object byte[] $Bytes
  [Security.Cryptography.RandomNumberGenerator]::Create().GetBytes($b)
  -join ($b | ForEach-Object { $_.ToString('x2') })
}

# Sets KEY=value in .env (LF line endings, no BOM), keeping every other line.
function Set-EnvValue([string]$File, [string]$Key, [string]$Value) {
  $lines = @(Get-Content $File)
  $found = $false
  $lines = $lines | ForEach-Object { if ($_ -match "^$Key=") { $found = $true; "$Key=$Value" } else { $_ } }
  if (-not $found) { $lines += "$Key=$Value" }
  [IO.File]::WriteAllText($File, (($lines -join "`n") + "`n"), (New-Object Text.UTF8Encoding($false)))
}

foreach ($c in 'git', 'docker') {
  if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { throw "$c not found (ARTEX needs Git and Docker Desktop)" }
}
$ErrorActionPreference = 'Continue'
docker info *> $null
$dockerUp = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'
if (-not $dockerUp) { throw 'Docker is not running: start Docker Desktop and run this again' }

if ($Stop) {
  Push-Location $Dir
  try { Invoke-Native docker ($ComposeArgs + 'down') } finally { Pop-Location }
  return
}

# --- Claude Code MCP server "artex" -----------------------------------------------------
$McpPy = "$Root\venv\Scripts\python.exe"
function Register-ArtexMcp {
  Copy-Item (Join-Path $PSScriptRoot 'artex_mcp.py') $Root -Force
  if (-not (Test-Path $McpPy)) { Warn 'no re-env venv: run install-windows.ps1 first, then this again for the MCP server'; return }
  if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Warn 'claude CLI not found: MCP server "artex" not registered'; return }
  $ErrorActionPreference = 'Continue'
  $cur = (claude mcp get artex 2>&1) -join "`n"
  if ($LASTEXITCODE -eq 0 -and $cur -match 'artex_mcp\.py') { return }
  claude mcp remove -s user artex *> $null
  claude mcp add -s user artex -- $McpPy "$Root\artex_mcp.py" *> $null
  if ($LASTEXITCODE -eq 0) { Say 'MCP server "artex" registered for Claude Code (restart Claude Code to load it)' }
}

if ($ConnectClaude) {
  $sec = Read-Host -AsSecureString 'ARTEX console password (the one you chose on first login)'
  $pw = [Runtime.InteropServices.Marshal]::PtrToStringBSTR([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  try {
    $null = Invoke-RestMethod -Method Post -Uri 'http://127.0.0.1:8787/api/auth/login' -ContentType 'application/json' `
      -Body (@{ username = 'ARTEX'; password = $pw } | ConvertTo-Json)
  } catch { throw "login failed: $($_.Exception.Message) (set the password at http://localhost:8787 first)" }
  $file = Join-Path $Dir '.claude-mcp'
  [IO.File]::WriteAllText($file, "$pw`n", (New-Object Text.UTF8Encoding($false)))
  $pw = $null
  # Readable by the current user only.
  & icacls $file /inheritance:r /grant:r "$($env:USERNAME):(R,W)" *> $null
  Register-ArtexMcp
  Say "password stored in $file; Claude Code can use ARTEX after a restart"
  return
}

# --- checkout at the release tag ---------------------------------------------------
New-Item -ItemType Directory -Force -Path $Root | Out-Null
$fresh = -not (Test-Path "$Dir\.git")
if ($fresh) {
  Say "clone $Repo"
  # LF in the checkout: the files are read inside Linux containers.
  Invoke-Native git @('clone', '--quiet', '-c', 'core.autocrlf=false', $Repo, $Dir)
}
Invoke-Native git @('-C', $Dir, 'fetch', '--quiet', '--tags', '--force', 'origin')
if (-not $Tag) {
  $rel = Invoke-RestMethod -Uri 'https://api.github.com/repos/BaaRai/ARTEX/releases/latest' -Headers @{ 'User-Agent' = 're-env-installer' }
  $Tag = $rel.tag_name
}
$ErrorActionPreference = 'Continue'
$prev = (& git -C $Dir describe --tags --exact-match 2>$null)
$ErrorActionPreference = 'Stop'
Invoke-Native git @('-C', $Dir, 'checkout', '--quiet', '--detach', "refs/tags/$Tag")
Say "release $Tag$(if ($prev -and $prev -ne $Tag) { " (was $prev)" })"

# --- .env ---------------------------------------------------------------------------
$EnvFile = Join-Path $Dir '.env'
if (-not (Test-Path $EnvFile)) {
  Copy-Item (Join-Path $Dir '.env.example') $EnvFile
  Set-EnvValue $EnvFile 'POSTGRES_PASSWORD' (New-Secret 18)
  Set-EnvValue $EnvFile 'ARTEX_RUNNER_TOKEN' (New-Secret 32)
  Say '.env created (random database password and runner token)'
}
Set-EnvValue $EnvFile 'ARTEX_IMAGE_TAG' ($Tag -replace '^v', '')

# --- images and start -------------------------------------------------------------------
Push-Location $Dir
try {
  Say 'pull images (artex, runner, worker, egress proxy, postgres)'
  Invoke-Native docker ($ComposeArgs + @('--profile', 'build-only', 'pull', '--quiet'))
  Invoke-Native docker ($ComposeArgs + @('up', '-d', '--remove-orphans'))
  $ok = $false
  foreach ($i in 1..60) {
    try { $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/health' -TimeoutSec 3; if ($h.ok) { $ok = $true; break } } catch {}
    Start-Sleep -Seconds 2
  }
  if (-not $ok) { Warn 'no answer from http://127.0.0.1:8787/api/health yet; check: docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml logs --tail=120 artex' }
  else { Say 'running -> http://localhost:8787' }
  if ($fresh) {
    # The token line appears shortly after the health check answers.
    $ErrorActionPreference = 'Continue'
    $tok = $null
    foreach ($i in 1..10) {
      $m = docker @ComposeArgs logs artex 2>&1 | ForEach-Object { "$_" } |
        Select-String -Pattern 'Setup token for the /setup page:\s*(\S+)' | Select-Object -Last 1
      if ($m) { $tok = $m.Matches[0].Groups[1].Value; break }
      Start-Sleep -Seconds 1
    }
    $ErrorActionPreference = 'Stop'
    if ($tok) { Say "open http://localhost:8787, setup token: $tok" }
    else { Say 'setup token: docker compose -f docker-compose.ghcr.yml -f docker-compose.desktop.yml logs artex | findstr /C:"Setup token"' }
  }
  Register-ArtexMcp
  if (-not (Test-Path (Join-Path $Dir '.claude-mcp'))) {
    Say 'to let Claude Code drive ARTEX: set the console password, then run this script with -ConnectClaude'
  }
  # Images of earlier releases are no longer used.
  $ErrorActionPreference = 'Continue'
  $cur = ':' + ($Tag -replace '^v', '')
  docker images --format '{{.Repository}}:{{.Tag}}' 2>$null |
    Where-Object { $_ -like 'ghcr.io/baarai/artex*' -and -not $_.EndsWith($cur) } |
    ForEach-Object { docker rmi $_ *> $null; if ($LASTEXITCODE -eq 0) { Say "removed old image $_" } }
} finally { Pop-Location }
