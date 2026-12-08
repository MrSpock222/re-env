<#
.SYNOPSIS
  Keeps the reverse-engineering toolbox (and ARTEX, if installed) up to date on Windows.

.DESCRIPTION
  One run:
    1. pulls this repository (fast-forward only), so reviewed changes such as a new skill
       version arrive first
    2. upgrades uv (winget)
    3. runs install-windows.ps1 -Update: Ghidra (SHA-256 from its release notes), Python
       tools, capa rules, GUI tools
    4. updates ARTEX (artex.ps1: artex-claude merges new upstream releases, or the latest
       release with -Engine upstream) when $Root\artex exists and Docker runs
  Each run writes a log to $Root\logs (the last 20 are kept).

  -Register adds a Task Scheduler task "re-env update" for the current user (daily at
  -At, catches up after the PC was off, needs no admin rights). -Unregister removes it.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File update-windows.ps1
  powershell -ExecutionPolicy Bypass -File update-windows.ps1 -Register -At 04:00
  powershell -ExecutionPolicy Bypass -File update-windows.ps1 -Unregister
#>
param(
  [string]$Root = "$HOME\re-env",
  [switch]$Register,
  [switch]$Unregister,
  [string]$At = '04:00',
  [switch]$NoArtex
)
$ErrorActionPreference = 'Stop'
$Here = $PSScriptRoot
$TaskName = 're-env update'

function Say($msg) { Write-Host "[re-env update] $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[re-env update] $msg" -ForegroundColor Yellow }

if ($Unregister) {
  Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false -ErrorAction SilentlyContinue
  Say "task '$TaskName' removed"
  return
}

if ($Register) {
  $argList = "-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File `"$Here\update-windows.ps1`" -Root `"$Root`""
  if ($NoArtex) { $argList += ' -NoArtex' }
  $action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument $argList -WorkingDirectory $Here
  $trigger = New-ScheduledTaskTrigger -Daily -At $At
  $settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -RunOnlyIfNetworkAvailable `
    -ExecutionTimeLimit (New-TimeSpan -Hours 2) -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries
  $principal = New-ScheduledTaskPrincipal -UserId "$env:USERDOMAIN\$env:USERNAME" -LogonType Interactive -RunLevel Limited
  Register-ScheduledTask -TaskName $TaskName -Action $action -Trigger $trigger -Settings $settings `
    -Principal $principal -Description 'Updates the re-env reverse-engineering toolbox and ARTEX' -Force | Out-Null
  Say "task '$TaskName' runs daily at $At (missed runs start when the PC is on again)"
  Say "run it now: Start-ScheduledTask -TaskName '$TaskName'   logs: $Root\logs"
  return
}

$Logs = Join-Path $Root 'logs'
New-Item -ItemType Directory -Force -Path $Logs | Out-Null
$log = Join-Path $Logs ("update-{0:yyyy-MM-dd_HHmmss}.log" -f (Get-Date))
Start-Transcript -Path $log | Out-Null
$failed = @()
try {
  # 1. this repository
  if (Test-Path "$Here\.git") {
    Say 'git pull'
    $ErrorActionPreference = 'Continue'
    git -C $Here pull --ff-only 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { Warn 'git pull failed (local changes or offline), continuing with this version' }
    $ErrorActionPreference = 'Stop'
  }

  # 2. uv. While uv or uvx runs (MCP servers started with uvx), winget cannot replace uv.exe,
  # and a failed attempt leaves uvw.exe deleted: then wait for the next run.
  $uvBusy = Get-Process -Name uv, uvx, uvw -ErrorAction SilentlyContinue
  if ($uvBusy) { Say 'uv is in use, its upgrade waits for the next run' }
  elseif (Get-Command winget -ErrorAction SilentlyContinue) {
    $ErrorActionPreference = 'Continue'
    winget upgrade --id astral-sh.uv -e --silent --accept-source-agreements --accept-package-agreements --disable-interactivity 2>&1 |
      Select-String -Pattern 'Successfully|No available upgrade|No installed package' | ForEach-Object { "$_" }
    $ErrorActionPreference = 'Stop'
  }

  # Child stderr arrives as error records through the pipe: they must not abort the run.
  $ErrorActionPreference = 'Continue'

  # 3. toolbox (fresh PowerShell, so a script changed by the pull is read anew)
  $gui = @('die', 'x64dbg', 'radare2', 'imhex', 'procmon', 'procexp') | Where-Object { Test-Path (Join-Path $Root $_) }
  $installArgs = @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', "$Here\install-windows.ps1", '-Root', $Root, '-Update')
  if (-not $gui) { $installArgs += '-SkipGui' }
  # Piped through the host: output of a child process bypasses the transcript otherwise.
  & powershell.exe @installArgs 2>&1 | ForEach-Object { "$_" }
  if ($LASTEXITCODE -ne 0) { $failed += 'toolbox' }

  # 4. ARTEX
  $dockerUp = $false
  if (-not $NoArtex -and (Test-Path "$Root\artex\.git")) {
    $ErrorActionPreference = 'Continue'
    docker info *> $null
    $dockerUp = $LASTEXITCODE -eq 0
    $ErrorActionPreference = 'Stop'
    if (-not $dockerUp) { Warn 'Docker Desktop is not running: ARTEX is updated on the next run' }
  }
  if ($dockerUp) {
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File "$Here\artex.ps1" -Root $Root 2>&1 | ForEach-Object { "$_" }
    if ($LASTEXITCODE -ne 0) { $failed += 'ARTEX' }
  }
} catch {
  $failed += $_.Exception.Message
} finally {
  if ($failed) { Warn "finished with problems: $($failed -join '; ')" } else { Say 'everything up to date' }
  Stop-Transcript | Out-Null
  Get-ChildItem $Logs -Filter 'update-*.log' | Sort-Object Name -Descending | Select-Object -Skip 20 | Remove-Item -Force
}
if ($failed) { exit 1 }
