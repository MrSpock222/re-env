# Runs inside the re-env workspace sandbox (Windows Sandbox), started by its LogonCommand.
# Watches C:\share\inbox for commands from the host (workspace.py) and opens the requested
# tool with the requested file, maximized and in front, so the tool Claude is working with
# is always what you see in the workspace window.
#
# Command file (JSON): {"tool": "die", "file": "C:\\share\\targets\\abc123-spool.exe"}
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
}
'@

function Write-Status([string]$Text) {
  $o = @{ time = (Get-Date).ToString('s'); status = $Text } | ConvertTo-Json -Compress
  [IO.File]::WriteAllText((Join-Path $Outbox 'status.json'), $o)
}

function Show-Front([Diagnostics.Process]$P) {
  for ($i = 0; $i -lt 50 -and $P.MainWindowHandle -eq 0; $i++) { Start-Sleep -Milliseconds 200; $P.Refresh() }
  if ($P.MainWindowHandle -eq 0) { return }
  [Win]::ShowWindow($P.MainWindowHandle, 3) | Out-Null          # maximized
  [Win]::keybd_event(0x12, 0, 0, 0); [Win]::keybd_event(0x12, 0, 2, 0)   # ALT: lets us take the foreground
  [Win]::SetForegroundWindow($P.MainWindowHandle) | Out-Null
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
  return Join-Path $dst $m[1]
}

$opened = @{}   # "tool|file" -> process
Write-Status 'ready'
while ($true) {
  foreach ($f in Get-ChildItem $Inbox -Filter *.json -ErrorAction SilentlyContinue | Sort-Object Name) {
    $cmd = $null
    try { $cmd = Get-Content $f.FullName -Raw | ConvertFrom-Json } catch {}
    Remove-Item $f.FullName -Force -ErrorAction SilentlyContinue
    if (-not $cmd) { continue }
    $tool = "$($cmd.tool)".ToLower()
    $file = "$($cmd.file)"
    if ($file -and -not $file.StartsWith('C:\share\', 'OrdinalIgnoreCase')) { $file = '' }   # only files the host copied in
    $key = "$tool|$file"
    $p = $opened[$key]
    if ($p -and -not $p.HasExited) { Show-Front $p; Write-Status "front: $tool $file"; continue }
    if ($tool -eq 'explorer') {
      Start-Process explorer.exe -ArgumentList (Join-Path $Share 'targets'); Write-Status 'explorer'; continue
    }
    $exe = Get-ToolExe $tool
    if (-not $exe -or -not (Test-Path $exe)) { Write-Status "unknown or missing tool: $tool"; continue }
    try {
      $p = if ($file) { Start-Process $exe -ArgumentList "`"$file`"" -PassThru } else { Start-Process $exe -PassThru }
      $opened[$key] = $p
      Show-Front $p
      Write-Status "opened: $tool $file"
    } catch { Write-Status "failed: $tool $($_.Exception.Message)" }
  }
  Start-Sleep -Milliseconds 300
}
