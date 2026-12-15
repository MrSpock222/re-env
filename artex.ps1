<#
.SYNOPSIS
  Installs or updates ARTEX on Windows with Docker Desktop, by default as artex-claude:
  ARTEX with Claude Code as its engine, no LLM API.

.DESCRIPTION
  Engine "claude" (default): our fork github.com/MrSpock222/artex-claude (private).
    - clones it into $Root\artex, or switches an existing ARTEX checkout to it (remote
      `upstream` = BaaRai/ARTEX); .env, the database and all data stay
    - merges new upstream ARTEX releases with claude\update.py (tests in Docker; on a
      conflict or failure it keeps the last working build)
    - builds all images from the checkout and starts ARTEX with ARTEX_ENGINE=claude-code,
      the Docker Desktop overlay and the Ghidra sidecar
    - starts the Claude Code launcher (claude\launcher.py) hidden and registers it as the
      scheduled task "re-env ARTEX Claude launcher" (at logon): pressing Start in the ARTEX
      console then runs every planner/worker on Claude Code, live in the console
  Engine "api" (-Api): ARTEX "normally" per Anthropic API, from the same artex-claude build,
    database and port as "claude" (so switching keeps every task): ARTEX_ENGINE=api, the
    launcher task is stopped and removed, and ARTEX's own agents call the Anthropic API with
    an LLM profile. The first time it asks for the API key (hidden input, re_start.py
    --api-setup), stores it in $Root\artex-claude\anthropic-api-key (readable by you only)
    and puts it on the "Anthropic API - <model> - <effort>" profiles ("... Opus 5.5 - high"
    becomes active). -NewApiKey asks again. Back to Claude Code: -Engine claude. The Claude
    subscription is never used as an API key.
    -AimlApi: the same API mode, with AI/ML API (aimlapi.com, OpenAI-compatible) as the
    provider: asks for its key (re_start.py --api-setup --provider aimlapi), stores it in
    $Root\artex-claude\aimlapi-api-key (readable by you only), finds out which AI/ML API
    models the key may use and creates "AI/ML API - <model> - <effort>" profiles for them; the
    first one becomes the active profile. -AimlApi -NewApiKey asks for that key again. Both
    providers can be set up at once: -Api makes the Anthropic profile active, -AimlApi the
    AI/ML API one; without either (the nightly update) the profiles of every provider whose
    key is stored are refreshed and the active one stays. The two are kept apart: ARTEX's
    failover holds only profiles of the active provider (AI/ML API: the selected model is
    retried, then Qwen4 as backup; never a Claude profile), and -Engine claude makes a
    Claude profile the active one again (re_start.py --claude-setup).
  Engine "upstream": the original ARTEX release with prebuilt GHCR images; its agents need
    an LLM profile (API key) in ARTEX.
  The engine choice is remembered in $Root\artex-claude\engine; the nightly re-env update
  runs this script again with the same engine. -NoUpdate only switches/starts (no git pull,
  upstream merge or image build, unless the images are missing): the desktop icons
  "ARTEX per API" and "ARTEX per Claude Code" use it.

  Both: writes .env once (random PostgreSQL password and runner token), waits for
  http://127.0.0.1:8787/api/health, prints the one-time setup token on a fresh install,
  and registers the Claude Code MCP server "artex" (artex_mcp.py). -ConnectClaude asks
  once for the console password (hidden input), checks it and stores it in
  $Root\artex\.claude-mcp, readable by you only; the launcher uses the same file.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File artex.ps1
  powershell -ExecutionPolicy Bypass -File artex.ps1 -ConnectClaude
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Api -NoUpdate
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Api -NewApiKey
  powershell -ExecutionPolicy Bypass -File artex.ps1 -AimlApi
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Engine claude -NoUpdate
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Engine upstream -Tag v0.7.1
  powershell -ExecutionPolicy Bypass -File artex.ps1 -Stop
#>
param(
  [string]$Root = "$HOME\re-env",
  [ValidateSet('', 'claude', 'api', 'upstream')][string]$Engine = '',
  [string]$Tag = '',
  [switch]$Stop,
  [switch]$ConnectClaude,
  [switch]$Api,
  [switch]$AimlApi,
  [switch]$NewApiKey,
  [switch]$NoUpdate
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$UpstreamRepo = 'https://github.com/BaaRai/ARTEX.git'
$ForkRepo = 'https://github.com/MrSpock222/artex-claude.git'
$Dir = Join-Path $Root 'artex'
$StateDir = Join-Path $Root 'artex-claude'
$EngineFile = Join-Path $StateDir 'engine'
$LauncherTask = 're-env ARTEX Claude launcher'
$Py = "$Root\venv\Scripts\python.exe"
$PyW = "$Root\venv\Scripts\pythonw.exe"

function Say($msg) { Write-Host "[artex] $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[artex] $msg" -ForegroundColor Yellow }

# Native commands: PowerShell 5.1 turns their stderr into errors under 'Stop'.
function Invoke-Native([string]$Exe, [string[]]$CmdArgs) {
  $ErrorActionPreference = 'Continue'
  & $Exe @CmdArgs 2>&1 | ForEach-Object { "$_" }
  if ($LASTEXITCODE -ne 0) { throw "$Exe $($CmdArgs -join ' ') failed ($LASTEXITCODE)" }
}
function Test-Native([string]$Exe, [string[]]$CmdArgs) {
  $ErrorActionPreference = 'Continue'
  & $Exe @CmdArgs *> $null
  return $LASTEXITCODE -eq 0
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

# --- engine choice ------------------------------------------------------------------------
New-Item -ItemType Directory -Force -Path $StateDir | Out-Null
if ($Api -or $AimlApi) { $Engine = 'api' }
if (-not $Engine) {
  $Engine = if (Test-Path $EngineFile) { (Get-Content $EngineFile -TotalCount 1).Trim() } else { 'claude' }
  if ($Engine -notin 'claude', 'api', 'upstream') { $Engine = 'claude' }
}
# The same artex-claude build runs both ways: Claude Code launcher, or ARTEX's own agents per API.
if ($Engine -ne 'upstream') { $env:ARTEX_ENGINE = if ($Engine -eq 'api') { 'api' } else { 'claude-code' } }
[IO.File]::WriteAllText($EngineFile, "$Engine`n", (New-Object Text.UTF8Encoding($false)))

function Get-ComposeArgs {
  if ($Engine -eq 'upstream') { return @('compose', '-f', 'docker-compose.ghcr.yml', '-f', 'docker-compose.desktop.yml') }
  $a = @('compose', '-f', 'docker-compose.yml', '-f', 'docker-compose.desktop.yml')
  if (Test-Path (Join-Path $Dir 'docker-compose.ghidra.yml')) { $a += @('-f', 'docker-compose.ghidra.yml') }
  return $a + @('-f', 'docker-compose.claude.yml')
}

# --- Claude Code launcher (scheduled task at logon, hidden) --------------------------------
function Stop-Launcher {
  if (Get-ScheduledTask -TaskName $LauncherTask -ErrorAction SilentlyContinue) {
    Stop-ScheduledTask -TaskName $LauncherTask -ErrorAction SilentlyContinue
  }
  # A launcher started by hand holds the lock file; its PID is in it.
  $lock = Join-Path $StateDir 'launcher.lock'
  if (Test-Path $lock) {
    $launcherPid = (Get-Content $lock -TotalCount 1 -ErrorAction SilentlyContinue)
    if ($launcherPid -match '^\d+$') {
      $p = Get-Process -Id $launcherPid -ErrorAction SilentlyContinue
      if ($p -and $p.ProcessName -like 'python*') { Stop-Process -Id $launcherPid -Force -ErrorAction SilentlyContinue }
    }
  }
}

function Unregister-Launcher {
  Stop-Launcher
  if (Get-ScheduledTask -TaskName $LauncherTask -ErrorAction SilentlyContinue) {
    Unregister-ScheduledTask -TaskName $LauncherTask -Confirm:$false
    Say "scheduled task '$LauncherTask' removed"
  }
}

function Start-Launcher {
  $script = Join-Path $Dir 'claude\launcher.py'
  if (-not (Test-Path $script)) { Warn "no ${script}: launcher not started"; return }
  if (-not (Test-Path $PyW)) { Warn 'no re-env venv: run install-windows.ps1 first; launcher not started'; return }
  if (-not (Test-Path (Join-Path $Dir '.claude-mcp'))) {
    Warn 'launcher needs the console password: set it at http://localhost:8787, then run this script with -ConnectClaude'
  }
  $action = New-ScheduledTaskAction -Execute $PyW -Argument "`"$script`"" -WorkingDirectory (Join-Path $Dir 'claude')
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -ExecutionTimeLimit ([TimeSpan]::Zero) -RestartCount 3 -RestartInterval (New-TimeSpan -Minutes 1) -MultipleInstances IgnoreNew
  $principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $LauncherTask -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
    -Description 'Runs ARTEX agent runs on Claude Code (artex-claude). Managed by re-env artex.ps1.' -Force | Out-Null
  Stop-Launcher
  Start-ScheduledTask -TaskName $LauncherTask
  Say "Claude Code launcher running (task '$LauncherTask', log: $Root\logs\artex-claude-launcher.log)"
}

foreach ($c in 'git', 'docker') {
  if (-not (Get-Command $c -ErrorAction SilentlyContinue)) { throw "$c not found (ARTEX needs Git and Docker Desktop)" }
}
$ErrorActionPreference = 'Continue'
docker info *> $null
$dockerUp = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'

if ($Stop) {
  Stop-Launcher
  if (-not $dockerUp) { Warn 'Docker is not running; nothing else to stop'; return }
  Push-Location $Dir
  try { Invoke-Native docker ((Get-ComposeArgs) + 'down') } finally { Pop-Location }
  return
}
if (-not $dockerUp) { throw 'Docker is not running: start Docker Desktop and run this again' }

# --- API mode: key and "Anthropic API" / "AI/ML API" profiles in ARTEX (asks for the key the first time) ---
function Invoke-ApiSetup {
  if (-not (Test-Path $Py)) { Warn 'no re-env venv: run install-windows.ps1 first, then this again with -Api'; return }
  if (-not (Test-Path (Join-Path $Dir '.claude-mcp'))) {
    Warn 'API setup needs the console password: set it at http://localhost:8787, then run this script with -ConnectClaude'
    return
  }
  $rs = Join-Path $PSScriptRoot 're_start.py'
  if (-not (Test-Path $rs)) { $rs = Join-Path $Root 're_start.py' }
  $provider = if ($AimlApi) { 'aimlapi' } elseif ($Api) { 'anthropic' } else { 'auto' }
  $a = @($rs, '--api-setup', '--provider', $provider)
  if ($NewApiKey) { $a += '--new-api-key' }
  $ErrorActionPreference = 'Continue'
  & $Py @a
  $code = $LASTEXITCODE
  $ErrorActionPreference = 'Stop'
  if ($code -ne 0) { Warn "API setup not finished; run again: artex.ps1 $(if ($AimlApi) { '-AimlApi' } else { '-Api' }) -NewApiKey" }
}

# Claude Code engine: a Claude profile is the active one again (after "ARTEX per DeepSeek").
function Invoke-ClaudeSetup {
  if (-not (Test-Path $Py) -or -not (Test-Path (Join-Path $Dir '.claude-mcp'))) { return }
  $rs = Join-Path $PSScriptRoot 're_start.py'
  if (-not (Test-Path $rs)) { $rs = Join-Path $Root 're_start.py' }
  $ErrorActionPreference = 'Continue'
  & $Py $rs --claude-setup
  $code = $LASTEXITCODE
  $ErrorActionPreference = 'Stop'
  if ($code -ne 0) { Warn 'could not set the Claude Code profile; RE Start does it at its next start' }
}

# --- Claude Code MCP server "artex" -----------------------------------------------------
function Register-ArtexMcp {
  Copy-Item (Join-Path $PSScriptRoot 'artex_mcp.py') $Root -Force
  if (-not (Test-Path $Py)) { Warn 'no re-env venv: run install-windows.ps1 first, then this again for the MCP server'; return }
  if (-not (Get-Command claude -ErrorAction SilentlyContinue)) { Warn 'claude CLI not found: MCP server "artex" not registered'; return }
  $ErrorActionPreference = 'Continue'
  $cur = (claude mcp get artex 2>&1) -join "`n"
  if ($LASTEXITCODE -eq 0 -and $cur -match 'artex_mcp\.py') { return }
  claude mcp remove -s user artex *> $null
  claude mcp add -s user artex -- $Py "$Root\artex_mcp.py" *> $null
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
  if ($Engine -eq 'claude') { Start-Launcher; Invoke-ClaudeSetup }
  if ($Engine -eq 'api') { Invoke-ApiSetup }
  Say "password stored in $file; Claude Code can use ARTEX after a restart"
  return
}

New-Item -ItemType Directory -Force -Path $Root | Out-Null
$fresh = -not (Test-Path "$Dir\.git")
# -NoUpdate: only switch the engine and start, when the artex-claude build is already there.
$quick = $false
if ($NoUpdate -and -not $fresh -and $Engine -ne 'upstream' -and
    (& git -C $Dir remote get-url origin 2>$null) -eq $ForkRepo -and
    (Test-Native docker @('image', 'inspect', 'artex-claude:local'))) { $quick = $true }

if ($quick) {
  Say "artex-claude $(& git -C $Dir rev-parse --short HEAD) (no update: -NoUpdate)"
} elseif ($Engine -ne 'upstream') {
  # --- checkout: our fork on main, upstream as second remote ---------------------------------
  if ($fresh) {
    Say "clone $ForkRepo"
    # LF in the checkout: the files are read inside Linux containers.
    Invoke-Native git @('clone', '--quiet', '-c', 'core.autocrlf=false', $ForkRepo, $Dir)
  } else {
    $origin = (& git -C $Dir remote get-url origin 2>$null)
    if ($origin -ne $ForkRepo) {
      Say "switching $Dir to artex-claude (was $origin); .env and data stay"
      Invoke-Native git @('-C', $Dir, 'remote', 'set-url', 'origin', $ForkRepo)
    }
  }
  Invoke-Native git @('-C', $Dir, 'config', 'core.autocrlf', 'false')
  if (-not (Test-Native git @('-C', $Dir, 'remote', 'get-url', 'upstream'))) {
    Invoke-Native git @('-C', $Dir, 'remote', 'add', 'upstream', $UpstreamRepo)
  }
  Invoke-Native git @('-C', $Dir, 'fetch', '--quiet', 'origin')
  Invoke-Native git @('-C', $Dir, 'fetch', '--quiet', '--tags', '--force', 'upstream')
  $branch = (& git -C $Dir rev-parse --abbrev-ref HEAD 2>$null)
  if ($branch -ne 'main') {
    Invoke-Native git @('-C', $Dir, 'checkout', '--quiet', '-B', 'main', 'origin/main')
  } elseif (-not (Test-Native git @('-C', $Dir, 'merge', '--quiet', '--ff-only', 'origin/main'))) {
    # main holds local upstream merges from update.py: merge our fork changes on top.
    if (-not (Test-Native git @('-C', $Dir, 'merge', '--quiet', '--no-edit', 'origin/main'))) {
      & git -C $Dir merge --abort *> $null
      Warn 'artex-claude changes from GitHub conflict with local upstream merges; kept the current build'
    }
  }
  Say "artex-claude $(& git -C $Dir rev-parse --short HEAD)"
} else {
  # --- checkout: original ARTEX at the release tag -------------------------------------------
  if ($fresh) {
    Say "clone $UpstreamRepo"
    Invoke-Native git @('clone', '--quiet', '-c', 'core.autocrlf=false', $UpstreamRepo, $Dir)
  } elseif ((& git -C $Dir remote get-url origin 2>$null) -ne $UpstreamRepo) {
    Warn 'switching back from artex-claude to the original ARTEX; the database may already have a newer schema'
    Invoke-Native git @('-C', $Dir, 'remote', 'set-url', 'origin', $UpstreamRepo)
  }
  Unregister-Launcher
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
}

# --- .env ---------------------------------------------------------------------------
$EnvFile = Join-Path $Dir '.env'
if (-not (Test-Path $EnvFile)) {
  Copy-Item (Join-Path $Dir '.env.example') $EnvFile
  Set-EnvValue $EnvFile 'POSTGRES_PASSWORD' (New-Secret 18)
  Set-EnvValue $EnvFile 'ARTEX_RUNNER_TOKEN' (New-Secret 32)
  Say '.env created (random database password and runner token)'
}
if ($Engine -eq 'upstream') { Set-EnvValue $EnvFile 'ARTEX_IMAGE_TAG' ($Tag -replace '^v', '') }
else { Set-EnvValue $EnvFile 'ARTEX_ENGINE' $env:ARTEX_ENGINE }
# API mode: no Claude Code launcher (it only works with ARTEX_ENGINE=claude-code).
if ($Engine -eq 'api') { Unregister-Launcher }

# --- images and start -------------------------------------------------------------------
$ComposeArgs = Get-ComposeArgs
Push-Location $Dir
try {
  if ($quick) {
  } elseif ($Engine -ne 'upstream') {
    if (Test-Path $Py) {
      Say 'checking for a new upstream ARTEX release (claude\update.py)'
      $ErrorActionPreference = 'Continue'
      & $Py (Join-Path $Dir 'claude\update.py') --no-restart 2>&1 | ForEach-Object { "  $_" }
      $code = $LASTEXITCODE
      $ErrorActionPreference = 'Stop'
      switch ($code) {
        0 {}
        2 { Warn 'the new upstream release conflicts with artex-claude; kept the last working build (see the log above)' }
        3 { Warn 'the new upstream release failed tests or build; rolled back to the last working build' }
        default { Warn "update check failed ($code); continuing with the current build" }
      }
    } else { Warn 'no re-env venv: upstream update check skipped' }
    Say 'build images (artex-claude, runner, worker, egress proxy; first time ~10 min)'
    Invoke-Native docker ($ComposeArgs + @('--profile', 'build-only', 'build', '--quiet'))
    Invoke-Native docker ($ComposeArgs + @('pull', '--quiet', '--ignore-buildable'))
  } else {
    Say 'pull images (artex, runner, worker, egress proxy, postgres)'
    Invoke-Native docker ($ComposeArgs + @('--profile', 'build-only', 'pull', '--quiet'))
  }
  Invoke-Native docker ($ComposeArgs + @('up', '-d', '--remove-orphans'))
  $ok = $false
  foreach ($i in 1..60) {
    try { $h = Invoke-RestMethod -Uri 'http://127.0.0.1:8787/api/health' -TimeoutSec 3; if ($h.ok) { $ok = $true; break } } catch {}
    Start-Sleep -Seconds 2
  }
  if (-not $ok) { Warn "no answer from http://127.0.0.1:8787/api/health yet; check: docker $($ComposeArgs -join ' ') logs --tail=120 artex" }
  else { Say "running ($Engine engine$(if ($Engine -eq 'api') { ': ARTEX agents call the LLM API of their profile' })) -> http://localhost:8787" }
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
    else { Say "setup token: docker $($ComposeArgs -join ' ') logs artex | findstr /C:`"Setup token`"" }
  }
  Register-ArtexMcp
  # Results and uploads in the Downloads folder (Niklas' wish 2026-12-15): Downloads\ARTEX-Tasks
  # is a junction to ARTEX's task folders, so whatever the agents write is there at once. A link
  # and not a mount: the agents and the sandbox get no access to Downloads. Off: delete the link.
  try {
    $downloads = (New-Object -ComObject Shell.Application).Namespace('shell:Downloads').Self.Path
    if (-not $downloads) { $downloads = Join-Path $env:USERPROFILE 'Downloads' }
    $tasks = Join-Path $Dir 'data\tasks'
    New-Item -ItemType Directory -Force -Path $tasks | Out-Null
    $link = Join-Path $downloads 'ARTEX-Tasks'
    $item = Get-Item -LiteralPath $link -Force -ErrorAction SilentlyContinue
    if ($item -and $item.LinkType -eq 'Junction' -and $item.Target -ne $tasks) { $item.Delete(); $item = $null }
    if (-not $item -and (Test-Path -LiteralPath $downloads)) {
      New-Item -ItemType Junction -Path $link -Target $tasks | Out-Null
      Say "task folders in Downloads: $link"
    }
  } catch { Warn "could not create Downloads\ARTEX-Tasks: $_" }
  if (-not (Test-Path (Join-Path $Dir '.claude-mcp'))) {
    Say 'to let Claude Code drive ARTEX: set the console password, then run this script with -ConnectClaude'
  }
  if ($Engine -eq 'claude') { Start-Launcher; if ($ok) { Invoke-ClaudeSetup } }
  if ($Engine -eq 'api' -and $ok) { Invoke-ApiSetup }
  # Images that are no longer used.
  $ErrorActionPreference = 'Continue'
  $keep = if ($Engine -eq 'upstream') { ':' + ($Tag -replace '^v', '') } else { $null }
  docker images --format '{{.Repository}}:{{.Tag}}' 2>$null |
    Where-Object { $_ -like 'ghcr.io/baarai/artex*' -and (-not $keep -or -not $_.EndsWith($keep)) } |
    ForEach-Object { docker rmi $_ *> $null; if ($LASTEXITCODE -eq 0) { Say "removed old image $_" } }
} finally { Pop-Location }
