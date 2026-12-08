# Runs inside the re-env workspace sandbox (Windows Sandbox), started by its LogonCommand.
# Watches C:\share\inbox for commands from the host (workspace.py) and opens the requested
# tool with the requested file, maximized and in front, so the tool Claude is working with
# is always what you see in the workspace window.
#
# Command file (JSON): {"tool": "die", "file": "C:\\share\\targets\\abc123-spool.exe"}
#   optional for imhex: "select": [first, last]  -> ImHex selects these bytes and scrolls there
#   (what Claude is reading with hexdump), through ImHex's --select forwarding.
# Tools are mapped read-only from the host to C:\re-env-ro\<tool> and copied to C:\tools on
# first use (some write their settings next to the binary). The sandbox has no network.
$ErrorActionPreference = 'Continue'
$Share = 'C:\share'
$Inbox = Join-Path $Share 'inbox'
$Outbox = Join-Path $Share 'outbox'
$Ro = 'C:\re-env-ro'
$Tools = 'C:\tools'
New-Item -ItemType Directory -Force -Path $Inbox, $Outbox, $Tools | Out-Null

# tool -> folder below C:\re-env-ro, executable inside it
$Map = @{
  die     = @('die', 'die.exe')
  imhex   = @('imhex', 'imhex-gui.exe')
  x64dbg  = @('x64dbg', 'release\x64\x64dbg.exe')
  x32dbg  = @('x64dbg', 'release\x32\x32dbg.exe')
  procmon = @('procmon', 'Procmon64.exe')
  procexp = @('procexp', 'procexp64.exe')
}

Add-Type @'
using System;
using System.Runtime.InteropServices;
public static class Win {
  [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr h, int cmd);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
  [DllImport("user32.dll")] public static extern void keybd_event(byte vk, byte scan, int flags, int extra);
  [DllImport("user32.dll")] public static extern bool BringWindowToTop(IntPtr h);
  [DllImport("user32.dll")] public static extern void SwitchToThisWindow(IntPtr h, bool alt);
  [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
}
'@

# process names whose windows belong to a tool (ImHex forwards to a running instance and
# shows a splash window first, so the started process is not always the window's owner)
$Procs = @{
  die     = @('die')
  imhex   = @('imhex-gui', 'imhex')
  x64dbg  = @('x64dbg')
  x32dbg  = @('x32dbg')
  procmon = @('Procmon64', 'Procmon')
  procexp = @('procexp64', 'procexp')
}

function Write-Status([string]$Text) {
  $o = @{ time = (Get-Date).ToString('s'); status = $Text } | ConvertTo-Json -Compress
  [IO.File]::WriteAllText((Join-Path $Outbox 'status.json'), $o)
}

function Get-ToolWindow([string]$Tool, $P) {
  if ($P -and -not $P.HasExited) { $P.Refresh(); if ($P.MainWindowHandle -ne 0) { return $P.MainWindowHandle } }
  $w = Get-Process -Name $Procs[$Tool] -ErrorAction SilentlyContinue |
       Where-Object { $_.MainWindowHandle -ne 0 } | Sort-Object StartTime -Descending | Select-Object -First 1
  if ($w) { return $w.MainWindowHandle }
  return [IntPtr]::Zero
}

function Set-Front([IntPtr]$H) {
  [Win]::ShowWindow($H, 3) | Out-Null                                    # maximized
  [Win]::keybd_event(0x12, 0, 0, 0); [Win]::keybd_event(0x12, 0, 2, 0)   # ALT: lets us take the foreground
  [Win]::BringWindowToTop($H) | Out-Null
  [Win]::SetForegroundWindow($H) | Out-Null
  if ([Win]::GetForegroundWindow() -ne $H) { [Win]::SwitchToThisWindow($H, $true) }
}

# Brings the tool's window to the front. A tool that just started may show a splash window
# first and its main window later, so keep following the window for $Seconds.
function Show-Front([string]$Tool, $P, [int]$Seconds = 0) {
  $last = [IntPtr]::Zero
  $until = (Get-Date).AddSeconds([Math]::Max($Seconds, 10))
  do {
    $h = Get-ToolWindow $Tool $P
    if ($h -ne [IntPtr]::Zero -and $h -ne $last) { Set-Front $h; $last = $h; if ($Seconds -eq 0) { return } }
    Start-Sleep -Milliseconds 250
  } while ((Get-Date) -lt $until)
  if ($last -ne [IntPtr]::Zero) { Set-Front $last }
}

# Start arguments so a tool opens straight into its work, without first-start dialogs:
#   Procmon  /Quiet: no filter dialog at start. The Sysinternals licence (EULA) dialog of
#            Procmon and Process Explorer is skipped only when the operator accepted that
#            licence himself (workspace.py eula accept -> "eula": true in the command).
function Get-StartArgs([string]$Tool, [string]$File, [bool]$Eula) {
  $a = @()
  switch ($Tool) {
    'procmon' { $a += '/Quiet'; if ($Eula) { $a += '/AcceptEula' } }
    'procexp' { if ($Eula) { $a += '/accepteula' } }
  }
  if ($File -and $Tool -notin @('procmon', 'procexp')) { $a += "`"$File`"" }
  return ,$a
}

function Select-Bytes([string]$Exe, $Sel) {
  if (-not $Sel -or $Sel.Count -lt 2) { return }
  # build the arguments first: in command mode "[int64]$x" would be passed as the text "[int64]4096"
  $selArgs = @('--select', ([int64]$Sel[0]).ToString(), ([int64]$Sel[1]).ToString())
  Start-Process $Exe -ArgumentList $selArgs -WindowStyle Hidden -Wait -ErrorAction SilentlyContinue
}

function Get-ToolExe([string]$Tool) {
  $m = $Map[$Tool]
  if (-not $m) { return $null }
  $dst = Join-Path $Tools $m[0]
  if (-not (Test-Path $dst)) {
    $src = Join-Path $Ro $m[0]
    if (-not (Test-Path $src)) { return $null }
    Write-Status "copying $Tool"
    Copy-Item $src $dst -Recurse -Force
  }
  if ($Tool -eq 'imhex') { Initialize-ImHex $dst }
  return Join-Path $dst $m[1]
}

# A fresh ImHex runs its first-start wizard (language, server contact, tutorial) over the
# file, so the file never shows. Seed its settings: no wizard, no server contact, no
# pattern pop-up, so ImHex opens straight into the hex view of the file.
function Initialize-ImHex([string]$Dir) {
  $cfg = Join-Path $Dir 'config\settings.json'
  if (Test-Path $cfg) { return }
  $v = ''
  $cli = Join-Path $Dir 'imhex.exe'
  if (Test-Path $cli) { try { $v = (& $cli --version-short 2>$null | Select-Object -Last 1) } catch {} }
  if (-not $v) { $v = '1.38.1' }
  New-Item -ItemType Directory -Force -Path (Split-Path $cfg) | Out-Null
  $seed = [ordered]@{
    'hex.builtin.setting.general' = [ordered]@{
      'hex.builtin.setting.general.prev_launch_version' = "$v".Trim()
      'hex.builtin.setting.general.server_contact' = 0
      'hex.builtin.setting.general.upload_crash_logs' = 0
      'hex.builtin.setting.general.show_tips' = $false
      'hex.builtin.setting.general.auto_load_patterns' = $false
    }
    'hex.builtin.setting.interface' = [ordered]@{ 'hex.builtin.setting.interface.achievement_popup' = $false }
  }
  [IO.File]::WriteAllText($cfg, ($seed | ConvertTo-Json -Depth 4))
}

$opened = @{}   # "tool|file" -> process
$self = $PSCommandPath
$selfTime = (Get-Item $self).LastWriteTimeUtc
Write-Status 'ready'
while ($true) {
  # the host copies a newer agent into the share: hand over to it (tools stay open)
  $t = (Get-Item $self -ErrorAction SilentlyContinue).LastWriteTimeUtc
  if ($t -and $t -ne $selfTime) {
    Start-Sleep -Seconds 1
    Start-Process powershell.exe -ArgumentList '-NoProfile', '-ExecutionPolicy', 'Bypass', '-WindowStyle', 'Hidden', '-File', $self -WindowStyle Hidden
    Write-Status 'agent updated'
    exit
  }
  foreach ($f in Get-ChildItem $Inbox -Filter *.json -ErrorAction SilentlyContinue | Sort-Object Name) {
    $cmd = $null
    try { $cmd = Get-Content $f.FullName -Raw | ConvertFrom-Json } catch {}
    Remove-Item $f.FullName -Force -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    $tool = "$($cmd.tool)".ToLower()
    $file = "$($cmd.file)"
    if ($file -and -not $file.StartsWith('C:\share\', 'OrdinalIgnoreCase')) { $file = '' }   # only files the host copied in
    $sel = $cmd.select
    $key = "$tool|$file"
    $p = $opened[$key]
    $running = ($p -and -not $p.HasExited) -or ($tool -eq 'imhex' -and $opened.ContainsKey($key) -and (Get-ToolWindow $tool $null) -ne [IntPtr]::Zero)
    if ($running) {
      if ($tool -eq 'imhex' -and $sel) { Select-Bytes (Get-ToolExe $tool) $sel }
      Show-Front $tool $p
      Write-Status "front: $tool $file $($sel -join '-')"
      continue
    }
    if ($tool -eq 'explorer') {
      Start-Process explorer.exe -ArgumentList (Join-Path $Share 'targets'); Write-Status 'explorer'; continue
    }
    $exe = Get-ToolExe $tool
    if (-not $exe -or -not (Test-Path $exe)) { Write-Status "unknown or missing tool: $tool"; continue }
    try {
      $startArgs = Get-StartArgs $tool $file ([bool]$cmd.eula)
      $p = if ($startArgs.Count) { Start-Process $exe -ArgumentList $startArgs -PassThru } else { Start-Process $exe -PassThru }
      $opened[$key] = $p
      Show-Front $tool $p 12
      if ($tool -eq 'imhex' -and $sel) {
        # a file that is still loading ignores the first selection: send it again
        Start-Sleep -Seconds 2; Select-Bytes $exe $sel; Start-Sleep -Seconds 3; Select-Bytes $exe $sel
        Show-Front $tool $p
      }
      Write-Status "opened: $tool $file $($sel -join '-')"
    } catch { Write-Status "failed: $tool $($_.Exception.Message)" }
  }
  Start-Sleep -Milliseconds 300
}
