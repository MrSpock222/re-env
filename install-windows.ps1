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
  (existing entries are kept unless -Force) and puts launchers on the desktop:
    "Ghidra Live (Claude).cmd"   Ghidra window that Claude drives over MCP (live mode)
    "Claude RE-Protokoll.cmd"    live log of every re-tools call
    "ARTEX per API.cmd"          ARTEX with its own agents on the Anthropic API (API key)
    "ARTEX per DeepSeek.cmd"     the same, with DeepSeek V4.1 Flash through AI/ML API
    "ARTEX per Claude Code.cmd"  ARTEX back on Claude Code (artex-claude launcher)

  -Update brings an existing install to the latest releases (update-windows.ps1 calls it):
  Ghidra (checked against the SHA-256 in its release notes), the Python tools, capa rules
  matching the installed capa, and the GUI tools. Versions are recorded in versions.txt.
  The skill stays pinned to the reviewed hashes in skill-manifest.txt.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File install-windows.ps1
  powershell -ExecutionPolicy Bypass -File install-windows.ps1 -SkipGui -Force
  powershell -ExecutionPolicy Bypass -File install-windows.ps1 -Update
#>
param(
  [string]$Root = "$HOME\re-env",
  [switch]$SkipGui,
  [switch]$Force,
  [switch]$Update
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'   # Invoke-WebRequest is very slow with progress bars
[Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12

$GhidraTag = 'Ghidra_12.2_build'
$GhidraSha = '2c2cd776db3c1f6a097ba418922378ac3649cadd5e844a6f5f088ae628a7be67'
$CapaRulesTag = 'v10.0.0'   # matches flare-capa in requirements.txt
# Commit of the reviewed skill version (v2.2.10); skill-manifest.txt holds its file hashes.
$SkillRef = 'c0bc5ddbca265ce82b13404fd21d91f621ee1fc7'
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

# Replaces $Dest with the freshly unpacked $New. A folder whose files are in use (a running
# tool) cannot be renamed on Windows: then the old version stays and $New is removed.
function Switch-Dir([string]$New, [string]$Dest) {
  $old = "$Dest.old"
  if (Test-Path $old) { Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }
  if (Test-Path $Dest) {
    try { Rename-Item $Dest (Split-Path $old -Leaf) -ErrorAction Stop }
    catch {
      Remove-Item $New -Recurse -Force -ErrorAction SilentlyContinue
      throw "$(Split-Path $Dest -Leaf) is in use (close it and run the update again)"
    }
  }
  Rename-Item $New (Split-Path $Dest -Leaf)
  if (Test-Path $old) { Remove-Item $old -Recurse -Force -ErrorAction SilentlyContinue }
}

# versions.txt: name=version of everything installed from a moving release.
$VersionsFile = Join-Path $Root 'versions.txt'
$Versions = @{}
function Read-Versions {
  if (Test-Path $VersionsFile) {
    foreach ($l in Get-Content $VersionsFile) { if ($l -match '^([^=]+)=(.*)$') { $Versions[$Matches[1]] = $Matches[2] } }
  }
}
function Set-Version([string]$Name, [string]$Value) {
  $Versions[$Name] = $Value
  $text = ($Versions.Keys | Sort-Object | ForEach-Object { "$_=$($Versions[$_])" }) -join "`n"
  Write-Utf8 $VersionsFile "$text`n"
}

# Installs one optional portable tool; a failure only warns. With -Update an installed tool
# is replaced when its latest release differs from the recorded one.
function Install-Portable([string]$Name, [string]$Check, [string]$Repo, [string]$Pattern, [string]$Url) {
  $dest = Join-Path $Root $Name
  $present = Test-Path (Join-Path $dest $Check)
  if ($present -and -not $Force -and -not $Update) { Say "$Name already there"; return }
  try {
    if ($Repo) {
      $rel = Get-Release $Repo ''
      $ver = $rel.tag_name
      $Url = Get-AssetUrl $rel $Pattern
    } else {
      # Sysinternals has no release tags: its Last-Modified header stands in for one.
      $ver = (Invoke-WebRequest -Uri $Url -Method Head -UseBasicParsing).Headers['Last-Modified'] -join ''
    }
    if ($present -and -not $Force -and $Versions[$Name] -eq $ver) { Say "$Name $ver is current"; return }
    $zip = Join-Path $env:TEMP "$Name.zip"
    Save-File $Url $zip
    Expand-Zip $zip "$dest.new"
    Remove-Item $zip -Force
    Switch-Dir "$dest.new" $dest
    Set-Version $Name $ver
    Say "$Name $ver -> $dest"
  } catch { Warn "$Name skipped: $($_.Exception.Message)" }
}

New-Item -ItemType Directory -Force -Path $Root | Out-Null
Read-Versions
Copy-Item (Join-Path $Here 're_mcp.py'), (Join-Path $Here 'mcp_check.py'), (Join-Path $Here 'requirements.txt'), (Join-Path $Here 'skill-manifest.txt'), (Join-Path $Here 'workspace.py'), (Join-Path $Here 'workspace-agent.ps1'), (Join-Path $Here 'patch_pyghidra_gui.py'), (Join-Path $Here 're_start.py'), (Join-Path $Here 'ghidra_follow.py'), (Join-Path $Here 'control_bridge.py'), (Join-Path $Here 're_gui.py') $Root -Force
# tool container (re_gui.py): built from this folder
Remove-Item (Join-Path $Root 'gui-container') -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Here 'gui-container') (Join-Path $Root 'gui-container') -Recurse -Force

# --- uv (Python manager) ------------------------------------------------------
# winget does not always put uv on the PATH of other processes (a scheduled task found none),
# so look in the places the two installers use.
function Find-Uv {
  $c = Get-Command uv -ErrorAction SilentlyContinue
  if ($c) { return $c.Source }
  $dirs = @("$HOME\.local\bin", "$env:LOCALAPPDATA\Microsoft\WinGet\Links") +
    @(Get-ChildItem "$env:LOCALAPPDATA\Microsoft\WinGet\Packages\astral-sh.uv_*" -Directory -ErrorAction SilentlyContinue | ForEach-Object FullName)
  foreach ($d in $dirs) { if (Test-Path "$d\uv.exe") { $env:Path = "$d;$env:Path"; return "$d\uv.exe" } }
  $null
}
if (-not (Find-Uv)) {
  if (Get-Command winget -ErrorAction SilentlyContinue) {
    winget install --id astral-sh.uv -e --accept-source-agreements --accept-package-agreements --silent
  } else {
    Invoke-RestMethod https://astral.sh/uv/install.ps1 | Invoke-Expression
  }
  if (-not (Find-Uv)) { throw 'uv not found after installing it' }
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
$haveGhidra = Test-Path "$Ghidra\support\analyzeHeadless.bat"
if ($haveGhidra -and -not $Versions['ghidra']) { Set-Version 'ghidra' $GhidraTag }   # install from before versions.txt
$ghidraRel = $null
if ($Update) {
  # Take the latest release only with the SHA-256 that its release notes publish.
  try {
    $r = Get-Release 'NationalSecurityAgency/ghidra' ''
    if ($r.body -match 'SHA-256:\s*`?([0-9a-fA-F]{64})') {
      if ($r.tag_name -ne $Versions['ghidra']) { $ghidraRel = $r; $GhidraTag = $r.tag_name; $GhidraSha = $Matches[1].ToLower() }
    } else { Warn "no SHA-256 in the notes of $($r.tag_name): Ghidra stays at $($Versions['ghidra'])" }
  } catch { Warn "Ghidra release check failed: $($_.Exception.Message)" }
}
if (-not $haveGhidra -or $Force -or $ghidraRel) {
  if (-not $ghidraRel) { $ghidraRel = Get-Release 'NationalSecurityAgency/ghidra' $GhidraTag }
  $url = Get-AssetUrl $ghidraRel '\.zip$'
  $zip = Join-Path $env:TEMP 'ghidra.zip'
  Save-File $url $zip
  $sha = (Get-FileHash $zip -Algorithm SHA256).Hash.ToLower()
  if ($sha -ne $GhidraSha) { Remove-Item $zip -Force; throw "Ghidra checksum mismatch: $sha" }
  Expand-Zip $zip "$Ghidra.new"
  Remove-Item $zip -Force
  try { Switch-Dir "$Ghidra.new" $Ghidra; Set-Version 'ghidra' $GhidraTag; Say "Ghidra $GhidraTag installed" }
  catch { if (-not $haveGhidra) { throw }; Warn "Ghidra update skipped: $($_.Exception.Message)" }
}
$lp = "$Ghidra\support\launch.properties"
$props = (Get-Content $lp) -replace '^JAVA_HOME_OVERRIDE=.*', "JAVA_HOME_OVERRIDE=$($Jdk -replace '\\','/')"
Write-Utf8 $lp (($props -join "`r`n") + "`r`n")
Say "Ghidra: $Ghidra"

# --- Python tools ----------------------------------------------------------------
$Venv = Join-Path $Root 'venv'
$Py = "$Venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { uv venv --python 3.13 $Venv }
# Starts re_mcp.py and asks it for an MCP initialize answer: proves that the installed
# packages still fit the server code.
function Test-ReTools {
  # Done in Python: the stdin of a process started from Windows PowerShell 5.1 begins with a
  # BOM, which the server rejects. The first start after an upgrade is slow (bytecode
  # compile, virus scan of the new files), hence the long timeout.
  $ErrorActionPreference = 'Continue'
  $env:RE_ENV_HOME = $Root
  $msg = & $Py -I "$Root\mcp_check.py" 180 -- $Py "$Root\re_mcp.py" 2>&1
  $ok = $LASTEXITCODE -eq 0
  if (-not $ok) { Warn "re-tools check: $msg" }
  & "$Venv\Scripts\pyghidra-mcp.exe" --help *> $null
  if ($LASTEXITCODE -ne 0) { Warn 'pyghidra-mcp check: --help failed'; $ok = $false }
  $ok
}

$pinned = $true
if ($Update) {
  # requirements.txt pins a known-good set. -Update takes the newest release within the
  # same major version (0.x: same minor), because a new major (mcp 2) breaks the servers.
  $latest = Join-Path $Root 'requirements-latest.txt'
  $cap = [Text.RegularExpressions.MatchEvaluator] {
    param($m)
    $maj = [int]$m.Groups[2].Value; $min = [int]$m.Groups[3].Value
    $upper = if ($maj -gt 0) { "$($maj + 1)" } else { "0.$($min + 1)" }
    "$($m.Groups[1].Value)>=$($m.Groups[2].Value).$($m.Groups[3].Value)$($m.Groups[4].Value),<$upper"
  }
  $lines = Get-Content "$Root\requirements.txt" | ForEach-Object {
    [regex]::Replace($_, '^([A-Za-z0-9_.\-\[\]]+)==(\d+)\.(\d+)([^;\s#]*)', $cap)
  }
  Write-Utf8 $latest (($lines -join "`n") + "`n")
  uv pip install --python $Py --upgrade -r $latest
  if ($LASTEXITCODE -ne 0) { Warn 'upgrade failed, going back to the pinned set' }
  elseif (-not (Test-ReTools)) { Warn 'newest packages break re-tools or pyghidra-mcp, going back to the pinned set' }
  else { $pinned = $false }
}
if ($pinned) {
  uv pip install --python $Py -r "$Root\requirements.txt"
  if ($LASTEXITCODE -ne 0) { throw 'pip install failed' }
}
# Ghidra Live: let Ghidra restore its project before pyghidra-mcp opens it ("Project is Locked").
& $Py -I "$Root\patch_pyghidra_gui.py"
if ($Update) {
  # capa rules and signatures follow the capa version that is installed now.
  $capaVer = & $Py -c "import capa.version as v; print(v.__version__)" 2>$null
  if ($LASTEXITCODE -eq 0 -and $capaVer) { $CapaRulesTag = "v$("$capaVer".Trim())" }
}

# capa rules (YAML, matched to the capa version)
$Rules = Join-Path $Root 'capa-rules'
$capaChanged = $Update -and $Versions['capa-rules'] -ne $CapaRulesTag
if (-not (Test-Path "$Rules\nursery") -or $Force -or $capaChanged) {
  $zip = Join-Path $env:TEMP 'capa-rules.zip'
  try { Save-File "https://github.com/mandiant/capa-rules/archive/refs/tags/$CapaRulesTag.zip" $zip }
  catch { Save-File (Get-Release 'mandiant/capa-rules' '').zipball_url $zip }
  Expand-Zip $zip $Rules
  Remove-Item $zip -Force
  Set-Version 'capa-rules' $CapaRulesTag
}

# capa FLIRT signatures (library detection) from the capa source archive of the same tag
$Sigs = Join-Path $Root 'capa-sigs'
if (-not (Test-Path "$Sigs\*.sig") -or $Force -or $capaChanged) {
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
if (-not (Test-Path "$SkillDir\SKILL.md") -or $Force -or ($Update -and $Versions['skill'] -ne $SkillRef)) {
  $base = "https://raw.githubusercontent.com/encidxvii/claude-reverse-engineering-skill/$SkillRef/skills/reverse-engineering"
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
    Set-Version 'skill' $SkillRef
    Say "skill reverse-engineering -> $SkillDir"
  } else {
    Warn 'skill files missing or changed upstream, skill skipped'
    Remove-Item $stage -Recurse -Force
  }
}

# --- GUI and dynamic-analysis tools ----------------------------------------------
if (-not $SkipGui) {
  # DIE 4 names its zip die_win64_<ver>.zip; 3.x used die_win64_portable_<ver>.zip.
  Install-Portable 'die' 'die.exe' 'horsicq/DIE-engine' '(?i)^die_win64_(portable_)?[\d.]+(_x64)?\.zip$'
  Install-Portable 'x64dbg' 'release\x64\x64dbg.exe' 'x64dbg/x64dbg' '(?i)snapshot.*\.zip$'
  Install-Portable 'radare2' 'bin\radare2.exe' 'radareorg/radare2' '(?i)^radare2-[\d.]+-w64\.zip$'   # not r2blob (one binary) or arm64
  Install-Portable 'imhex' 'imhex-gui.exe' 'WerWolv/ImHex' '(?i)windows.*portable.*x86_64.*\.zip$'
  Install-Portable 'procmon' 'Procmon64.exe' '' '' 'https://download.sysinternals.com/files/ProcessMonitor.zip'
  Install-Portable 'procexp' 'procexp64.exe' '' '' 'https://download.sysinternals.com/files/ProcessExplorer.zip'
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
rem Ghidra Live already up (tool container re_gui.py, or another launcher window) holds port
rem 8765: say so instead of starting a second one that dies with "address already in use".
if exist "$Root\re_gui.py" "$Py" "$Root\re_gui.py" host-check --ask
if "%ERRORLEVEL%"=="3" (
  echo.
  pause
  exit /b 0
)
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

Write-Utf8 "$Desktop\Workspace (Claude).cmd" @"
@echo off
chcp 65001 >nul
title Workspace (Claude)
echo Opens the workspace window: a Windows Sandbox without network on the right half of the
echo screen. Detect It Easy, ImHex, ... come up in it with the file Claude is analysing.
"$Py" "$Root\workspace.py" start
timeout /t 5 >nul
"@

Write-Utf8 "$Desktop\RE Start (Claude).cmd" @"
@echo off
chcp 65001 >nul
title RE Start (Claude)
rem Checks and starts the whole suite (Docker, ARTEX, launcher, re-tools, Ghidra Live,
rem workspace, log window). Drop a file on this icon, or start it and type a file or URL.
"$Py" "$Root\re_start.py" %*
pause
"@

# ARTEX mode switch: per Anthropic API (ARTEX's own agents, key asked the first time) or per
# Claude Code (artex-claude launcher, the default). Same build, data and port; artex.ps1 -NoUpdate.
Write-Utf8 "$Desktop\ARTEX per API.cmd" @"
@echo off
chcp 65001 >nul
title ARTEX per API
rem Starts ARTEX "normally": its own agents call the Anthropic API with your API key (asked
rem the first time, stored in $Root\artex-claude\anthropic-api-key). The Claude Code launcher
rem stops. Back: "ARTEX per Claude Code". New key: artex.ps1 -Api -NewApiKey
powershell -NoProfile -ExecutionPolicy Bypass -File "$Here\artex.ps1" -Root "$Root" -Api -NoUpdate
if not errorlevel 1 start "" http://localhost:8787
pause
"@
Write-Utf8 "$Desktop\ARTEX per DeepSeek.cmd" @"
@echo off
chcp 65001 >nul
title ARTEX per DeepSeek
rem Starts ARTEX "normally" with DeepSeek V4.1 Flash through AI/ML API: asks for the AI/ML API
rem key the first time (stored in $Root\artex-claude\aimlapi-api-key), creates the "AI/ML API"
rem profiles. The Claude Code launcher stops. Back: "ARTEX per Claude Code".
rem New key: artex.ps1 -AimlApi -NewApiKey
powershell -NoProfile -ExecutionPolicy Bypass -File "$Here\artex.ps1" -Root "$Root" -AimlApi -NoUpdate
if not errorlevel 1 start "" http://localhost:8787
pause
"@
Write-Utf8 "$Desktop\ARTEX per Claude Code.cmd" @"
@echo off
chcp 65001 >nul
title ARTEX per Claude Code
rem Switches ARTEX back to artex-claude: the launcher runs every agent on Claude Code.
powershell -NoProfile -ExecutionPolicy Bypass -File "$Here\artex.ps1" -Root "$Root" -Engine claude -NoUpdate
if not errorlevel 1 start "" http://localhost:8787
pause
"@

# --- Claude Code hooks: tools Claude uses come up in the workspace window -----------------
# PreToolUse hook in ~/.claude/settings.json (user scope): re-tools calls open the matching
# GUI tool in the workspace sandbox (only while it is open), Ghidra Live calls bring Ghidra
# to the front in the same spot. ARTEX launcher runs use the same settings, so their calls
# show up too. Entries of an earlier run are replaced, everything else in the file is kept;
# a backup goes next to it. Turn off: create $Root\focus-off.
# PostToolUse hook ghidra_follow.py: after a Ghidra Live call on a function or address the
# CodeBrowser jumps there, so you see what the agent reads (off: create $Root\follow-off).
$Settings = Join-Path $HOME '.claude\settings.json'
New-Item -ItemType Directory -Force -Path (Split-Path $Settings) | Out-Null
if (Test-Path $Settings) { Copy-Item $Settings "$Settings.re-env.bak" -Force }
$hookPy = @'
import json, sys
from pathlib import Path
path, py, script, follow = Path(sys.argv[1]), sys.argv[2], sys.argv[3], sys.argv[4]
data = json.loads(path.read_text(encoding="utf-8") or "{}") if path.exists() else {}
pre = data.setdefault("hooks", {}).setdefault("PreToolUse", [])
pre[:] = [e for e in pre if not any("workspace.py" in h.get("command", "") for h in e.get("hooks", []))]
pre.append({"matcher": "mcp__re-tools__.*|mcp__ghidra-live__.*", "hooks": [
    {"type": "command", "command": f'"{py}" "{script}" hook', "timeout": 20}]})
post = data["hooks"].setdefault("PostToolUse", [])
post[:] = [e for e in post if not any("ghidra_follow.py" in h.get("command", "") for h in e.get("hooks", []))]
post.append({"matcher": "mcp__ghidra-live__.*|mcp__re-tools__radare2", "hooks": [
    {"type": "command", "command": f'"{py}" "{follow}" hook', "timeout": 10}]})
path.write_text(json.dumps(data, indent=2) + chr(10), encoding="utf-8")
'@
$ErrorActionPreference = 'Continue'
$hookPy | & $Py - $Settings $Py "$Root\workspace.py" "$Root\ghidra_follow.py"
$hookOk = $LASTEXITCODE -eq 0
$ErrorActionPreference = 'Stop'
if ($hookOk) { Say "workspace hook -> $Settings (turn off: create $Root\focus-off)" }
else { Warn "workspace hook skipped: $Settings is not valid JSON" }

# --- Kontrollzentrale: the desktop app around the whole suite ------------------------------
# Built on this PC into %LOCALAPPDATA%\Programs\Kontrollzentrale, shortcuts on the desktop and in
# the Start menu. Rebuilt only when its sources changed (stamp $Root\versions-kontrollzentrale.txt).
if (-not $SkipGui) {
  $ErrorActionPreference = 'Continue'
  $env:RE_ENV_HOME = $Root
  & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $Here 'kontrollzentrale\install-windows.ps1')
  if ($LASTEXITCODE -ne 0) { Warn 'Kontrollzentrale not built (see above)' }
  $ErrorActionPreference = 'Stop'
}

# --- Global Claude Code instructions: every project knows this environment ----------------
# claude_md.py writes claude-global.md into ~/.claude/CLAUDE.md between re-env markers (the
# rest of the file stays; backup CLAUDE.md.re-env.bak). Off: create $Root\claude-md-off.
Copy-Item (Join-Path $Here 'claude_md.py'), (Join-Path $Here 'claude-global.md') $Root -Force
$ErrorActionPreference = 'Continue'
$env:RE_ENV_HOME = $Root
& $Py -I "$Root\claude_md.py" "$Root\claude-global.md"
if ($LASTEXITCODE -ne 0) { Warn 'global CLAUDE.md not updated' }
$ErrorActionPreference = 'Stop'

Say "done. Root: $Root"
Say 'Restart Claude Code so it loads the MCP servers (check with: claude mcp list).'
