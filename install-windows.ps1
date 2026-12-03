<#
.SYNOPSIS
  Reverse-engineering toolbox for Claude Code on Windows (no admin rights needed).

.DESCRIPTION
  Installs into $HOME\re-env (portable, idempotent):
    - Microsoft OpenJDK 25 (or reuses one from $HOME\.jdks)
    - Ghidra 12.2 (official zip, SHA-256 checked) + pyghidra-mcp
    - Python venv (via uv): Detect It Easy, capa (+ rules), FLOSS, YARA, LIEF, r2pipe, Frida
    - GUI tools: Detect It Easy, x64dbg, radare2, ImHex, Process Monitor, Process Explorer
  Registers the Claude Code MCP servers "re-tools", "ghidra" and "ghidra-live"
  (existing entries are kept unless -Force) and puts two launchers on the desktop:
    "Ghidra Live (Claude).cmd"   Ghidra window that Claude drives over MCP (live mode)
    "Claude RE-Protokoll.cmd"    live log of every re-tools call

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install-windows.ps1
  powershell -ExecutionPolicy Bypass -File install-windows.ps1 -SkipGui -Force
#>
param(
  [string]$Root = "$HOME\re-env",
  [switch]$SkipGui,
  [switch]$Force
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with progress bars
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$GhidraTag = 'Ghidra_12.2_build'
$GhidraSha = '2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67'
$CapaRulesTag = 'v10.0.0'   # matches flare-capa in requirements.txt
$Here = $PSScriptRoot

# UTF-8 without BOM: keeps non-ASCII user names intact (Windows PowerShell 5.1 would add a BOM).
function Write-Utf8([string]$Path, [string]$Text) {
  [IO.File]::WriteAllText($Path, $Text, (New-Object Text.UTF8Encoding($false)))
}

function Say($msg) { Write-Host "[re-env] $msg" -ForegroundColor Cyan }
function Warn($msg) { Write-Host "[re-env] $msg" -ForegroundColor Yellow }

function Get-Release([string]$Repo, [string]$Tag) {
  $url = if ($Tag) { "https://api.github.com/repos/$Repo/releases/tags/$Tag" }
         else { "https://api.github.com/repos/$Repo/releases/latest" }
  Invoke-RestMethod -Uri $url -Headers @{ 'User-Agent' = 're-env-installer' }
}

function Get-AssetUrl($Release, [string]$Pattern) {
  $asset = $Release.assets | Where-Object { $_.name -match $Pattern } | Select-Object -First 1
  if (-not $asset) { throw "no asset matching '$Pattern' in $($Release.tag_name)" }
  $asset.browser_download_url
}

function Save-File([string]$Url, [string]$Out) {
  Say "download $Url"
  Invoke-WebRequest -Uri $Url -OutFile $Out -UseBasicParsing -Headers @{ 'User-Agent' = 're-env-installer' }
}

# Extracts a zip into $Dest. If the zip has a single top-level folder, its content lands in $Dest.
function Expand-Zip([string]$Zip, [string]$Dest) {
  $tmp = Join-Path $Root (".tmp-" + [guid]::NewGuid())   # same drive as $Dest, so Move-Item works
  New-Item -ItemType Directory -Path $tmp | Out-Null
  tar -xf $Zip -C $tmp
  if ($LASTEXITCODE -ne 0) { Expand-Archive -Path $Zip -DestinationPath $tmp -Force }
  $items = @(Get-ChildItem $tmp)
  $src = if ($items.Count -eq 1 -and $items[0].PSIsContainer) { $items[0].FullName } else { $tmp }
  if (Test-Path $Dest) { Remove-Item $Dest -Recurse -Force }
  Move-Item $src $Dest
  if (Test-Path $tmp) { Remove-Item $tmp -Recurse -Force }
}

# Installs one optional portable tool; a failure only warns.
function Install-Portable([string]$Name, [string]$Check, [scriptblock]$GetUrl) {
  $dest = Join-Path $Root $Name
  if ((Test-Path (Join-Path $dest $Check)) -and -not $Force) { Say "$Name already there"; return }
  try {
    $url = & $GetUrl
    $zip = Join-Path $env:TEMP "$Name.zip"
    Save-File $url $zip
    Expand-Zip $zip $dest
    Remove-Item $zip -Force
    Say "$Name -> $dest"
  } catch { Warn "$Name skipped: $($_.Exception.Message)" }
}

New-Item -ItemType Directory -Force -Path $Root | Out-Null
Copy-Item (Join-Path $Here 're_mcp.py'), (Join-Path $Here 'requirements.txt'), (Join-Path $Here 'skill-manifest.txt') $Root -Force

# --- uv (Python manager) ------------------------------------------------------
if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
  if (Get-Command winget -ErrorAction SilentlyContinue) {
    winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements --silent
  } else {
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
  }
  $env:Path = "$HOME\.local\bin;$env:LOCALAPPDATA\Microsoft\WinGet\Links;$env:Path"
}

# --- JDK 25 --------------------------------------------------------------------
$Jdk = Get-ChildItem "$HOME\.jdks" -Directory -ErrorAction SilentlyContinue |
  Where-Object { $_.Name -match '(^|[-_])25\.' -and (Test-Path "$($_.FullName)\bin\java.exe") } |
  Select-Object -First 1 -ExpandProperty FullName
if (-not $Jdk) {
  $Jdk = Join-Path $Root 'jdk'
  if (-not (Test-Path "$Jdk\bin\java.exe")) {
    $zip = Join-Path $env:TEMP 'jdk25.zip'
    Save-File 'https://aka.ms/download-jdk/microsoft-jdk-25-windows-x64.zip' $zip
    Expand-Zip $zip $Jdk
    Remove-Item $zip -Force
  }
}
Say "JDK: $Jdk"

# --- Ghidra ----------------------------------------------------------------------
$Ghidra = Join-Path $Root 'ghidra'
if (-not (Test-Path "$Ghidra\support\analyzeHeadless.bat") -or $Force) {
  $url = Get-AssetUrl (Get-Release 'NationalSecurityAgency/ghidra' $GhidraTag) '\.zip$'
  $zip = Join-Path $env:TEMP 'ghidra.zip'
  Save-File $url $zip
  $sha = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
  if ($sha -ne $GhidraSha) { throw "Ghidra checksum mismatch: $sha" }
  Expand-Zip $zip $Ghidra
  Remove-Item $zip -Force
}
$lp = "$Ghidra\support\launch.properties"
$props = (Get-Content $lp) -replace '^JAVA_HOME_OVERRIDE=.*', "JAVA_HOME_OVERRIDE=$($Jdk -replace '\\','/')"
Write-Utf8 $lp (($props -join "`r`n") + "`r`n")
Say "Ghidra: $Ghidra"

# --- Python tools ----------------------------------------------------------------
$Venv = Join-Path $Root 'venv'
$Py = "$Venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { uv venv --python 3.13 $Venv }
uv pip install --python $Py -r "$Root\requirements.txt"
if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }

# capa rules (YAML, matched to the capa version)
$Rules = Join-Path $Root 'capa-rules'
if (-not (Test-Path "$Rules\nursery") -or $Force) {
  $zip = Join-Path $env:TEMP 'capa-rules.zip'
  try { Save-File "https://github.com/mandiant/capa-rules/archive/refs/tags/$CapaRulesTag.zip" $zip }
  catch { Save-File (Get-Release 'mandiant/capa-rules' '').zipball_url $zip }
  Expand-Zip $zip $Rules
  Remove-Item $zip -Force
}

# capa FLIRT signatures (library detection) from the capa source archive of the same tag
$Sigs = Join-Path $Root 'capa-sigs'
if (-not (Test-Path "$Sigs\*.sig") -or $Force) {
  try {
    $zip = Join-Path $env:TEMP 'capa-src.zip'
    Save-File "https://github.com/mandiant/capa/archive/refs/tags/$CapaRulesTag.zip" $zip
    $src = Join-Path $Root '.tmp-capa-src'
    Expand-Zip $zip $src
    if (Test-Path $Sigs) { Remove-Item $Sigs -Recurse -Force }
    Move-Item "$src\sigs" $Sigs
    Remove-Item $src -Recurse -Force; Remove-Item $zip -Force
  } catch { Warn "capa signatures skipped: $($_.Exception.Message)" }
}

# --- Skill "reverse-engineering" (EncidXVII, Apache-2.0), pinned to reviewed file hashes --
$SkillDir = "$HOME\.claude\skills\reverse-engineering"
if (-not (Test-Path "$SkillDir\SKILL.md") -or $Force) {
  $base = 'https://raw.githubusercontent.com/encidxvii/claude-reverse-engineering-skill/main/skills/reverse-engineering'
  New-Item -ItemType Directory -Force -Path (Split-Path $SkillDir) | Out-Null
  $stage = Join-Path (Split-Path $SkillDir) '.tmp-re-skill'   # same drive as $SkillDir
  if (Test-Path $stage) { Remove-Item $stage -Recurse -Force }
  $ok = $true
  foreach ($line in Get-Content (Join-Path $Here 'skill-manifest.txt')) {
    $hash, $rel = $line -split '\s+', 2
    $out = Join-Path $stage ($rel -replace '/', '\')
    New-Item -ItemType Directory -Force -Path (Split-Path $out) | Out-Null
    try { Invoke-WebRequest -Uri "$base/$rel" -OutFile $out -UseBasicParsing } catch { $ok = $false; continue }
    if ((Get-FileHash $out -Algorithm SHA256).Hash.ToLower() -ne $hash) { $ok = $false }
  }
  if ($ok) {
    if (Test-Path $SkillDir) { Remove-Item $SkillDir -Recurse -Force }
    Move-Item $stage $SkillDir
    Say "skill reverse-engineering -> $SkillDir"
  } else {
    Warn 'skill files missing or changed upstream, skill skipped'
    Remove-Item $stage -Recurse -Force
  }
}

# --- GUI and dynamic-analysis tools ----------------------------------------------
if (-not $SkipGui) {
  Install-Portable 'die' 'die.exe' { Get-AssetUrl (Get-Release 'horsicq/DIE-engine' '') '(?i)win64_portable.*\.zip$' }
  Install-Portable 'x64dbg' 'release\x64\x64dbg.exe' { Get-AssetUrl (Get-Release 'x64dbg/x64dbg' '') '(?i)snapshot.*\.zip$' }
  Install-Portable 'radare2' 'bin\radare2.exe' { Get-AssetUrl (Get-Release 'radareorg/radare2' '') '(?i)w64\.zip$' }
  Install-Portable 'imhex' 'imhex-gui.exe' { Get-AssetUrl (Get-Release 'WerWolv/ImHex' '') '(?i)windows.*portable.*x86_64.*\.zip$' }
  Install-Portable 'procmon' 'Procmon64.exe' { 'https://download.sysinternals.com/files/ProcessMonitor.zip' }
  Install-Portable 'procexp' 'procexp64.exe' { 'https://download.sysinternals.com/files/ProcessExplorer.zip' }
}

# --- Claude Code MCP servers -----------------------------------------------------
$LiveProject = Join-Path $Root 'ghidra-live'
New-Item -ItemType Directory -Force -Path $LiveProject, "$Root\ghidra-projects" | Out-Null
if (Get-Command claude -ErrorAction SilentlyContinue) {
  function Add-Mcp([string]$Name, [string[]]$McpArgs) {
    # PowerShell 5.1 turns redirected native stderr into errors; 'Stop' would abort here.
    $ErrorActionPreference = 'Continue'
    claude mcp get $Name *> $null
    if ($LASTEXITCODE -eq 0 -and -not $Force) { Say "MCP '$Name' already registered, kept"; return }
    claude mcp remove -s user $Name *> $null
    claude mcp add -s user $Name @McpArgs
  }
  Add-Mcp 're-tools' @('-e', "RE_ENV_HOME=$Root", '-e', "GHIDRA_INSTALL_DIR=$Ghidra", '--', $Py, "$Root\re_mcp.py")
  Add-Mcp 'ghidra' @('-e', "GHIDRA_INSTALL_DIR=$Ghidra", '-e', "JAVA_HOME=$Jdk", '--',
    "$Venv\Scripts\pyghidra-mcp.exe", '--project-path', "$Root\ghidra-projects")
  Add-Mcp 'ghidra-live' @('--transport', 'http', 'http://127.0.0.1:8765/mcp')
} else {
  Warn 'claude CLI not found: install Claude Code, then run this script again to register the MCP servers'
}

# --- Live-mode launchers on the desktop ------------------------------------------
$Desktop = [Environment]::GetFolderPath('Desktop')
Write-Utf8 "$Desktop\Ghidra Live (Claude).cmd" @"
@echo off
chcp 65001 >nul
title Ghidra Live (Claude)
set GHIDRA_INSTALL_DIR=$Ghidra
set JAVA_HOME=$Jdk
echo Ghidra opens in a moment. Claude connects via the MCP server "ghidra-live".
echo Close any other Ghidra window that uses the same project first.
"$Venv\Scripts\pyghidra-mcp.exe" --gui -t streamable-http -p 8765 --project-path "$LiveProject" --project-name Live
pause
"@
Write-Utf8 "$Desktop\Claude RE-Protokoll.cmd" @"
@echo off
chcp 65001 >nul
title Claude RE-Protokoll
powershell -NoProfile -Command "if (-not (Test-Path '$Root\claude-live.log')) { New-Item -ItemType File -Force '$Root\claude-live.log' | Out-Null }; Get-Content -Wait -Tail 40 '$Root\claude-live.log'"
"@

Say "done. Root: $Root"
Say 'Restart Claude Code so it loads the MCP servers (check with: claude mcp list).'
