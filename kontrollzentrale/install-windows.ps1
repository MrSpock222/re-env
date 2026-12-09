# Builds the Kontrollzentrale app on this PC and installs it for the current user
# (%LOCALAPPDATA%\Programs\Kontrollzentrale) with shortcuts on the desktop and in the
# Start menu. Needs Node.js (installed with winget if missing). No admin rights.
#
#   powershell -ExecutionPolicy Bypass -File kontrollzentrale\install-windows.ps1 [-Force] [-Open]
param([switch]$Force, [switch]$Open)
$ErrorActionPreference = 'Stop'
$Here = Split-Path -Parent $MyInvocation.MyCommand.Path
$Root = if ($env:RE_ENV_HOME) { $env:RE_ENV_HOME } else { Join-Path $HOME 're-env' }
$Target = Join-Path $env:LOCALAPPDATA 'Programs\Kontrollzentrale'
function Say($m) { Write-Host "[kontrollzentrale] $m" -ForegroundColor Cyan }

if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
  Say 'Node.js wird installiert (winget)'
  winget install --id OpenJS.NodeJS.LTS -e --silent --accept-package-agreements --accept-source-agreements | Out-Null
  $env:Path = [Environment]::GetEnvironmentVariable('Path', 'Machine') + ';' + [Environment]::GetEnvironmentVariable('Path', 'User')
  if (-not (Get-Command npm -ErrorAction SilentlyContinue)) { throw 'Node.js fehlt: https://nodejs.org installieren, dann erneut starten' }
}

New-Item -ItemType Directory -Force -Path $Root | Out-Null
# The bridge imports re_start.py from the suite: copy both, so the model list and the
# start options always match this app.
Copy-Item (Join-Path $Here '..\control_bridge.py'), (Join-Path $Here '..\re_start.py'), (Join-Path $Here '..\re_gui.py'), (Join-Path $Here '..\workspace.py'), (Join-Path $Here '..\requirements.txt'), (Join-Path $Here '..\patch_pyghidra_gui.py') $Root -Force
# the tool container (Ghidra Live, ImHex, DIE inside the app) is built from this folder
Remove-Item (Join-Path $Root 'gui-container') -Recurse -Force -ErrorAction SilentlyContinue
Copy-Item (Join-Path $Here '..\gui-container') (Join-Path $Root 'gui-container') -Recurse -Force
$Stamp = Join-Path $Root 'versions-kontrollzentrale.txt'
$files = @(Get-ChildItem -Recurse -File (Join-Path $Here 'src'), (Join-Path $Here 'build')) +
         @(Get-Item (Join-Path $Here 'package.json'), (Join-Path $Here 'package-lock.json'), (Join-Path $Here '..\control_bridge.py'), (Join-Path $Here '..\re_start.py'))
$sha = [Security.Cryptography.SHA256]::Create()
$all = ($files | Sort-Object FullName | ForEach-Object { (Get-FileHash $_.FullName -Algorithm SHA256).Hash }) -join ''
$Sum = ([BitConverter]::ToString($sha.ComputeHash([Text.Encoding]::UTF8.GetBytes($all))) -replace '-', '').Substring(0, 16)
$Exe = Join-Path $Target 'Kontrollzentrale.exe'

if (-not $Force -and (Test-Path $Exe) -and ((Get-Content $Stamp -ErrorAction SilentlyContinue) -eq $Sum)) {
  Say "aktuell ($Sum)"
} else {
  Say 'baue die App (ein bis zwei Minuten)'
  Push-Location $Here
  try {
    & npm ci --no-audit --no-fund
    if ($LASTEXITCODE -ne 0) { throw 'npm ci fehlgeschlagen' }
    & npx electron-builder --win dir --publish never
    if ($LASTEXITCODE -ne 0) { throw 'electron-builder fehlgeschlagen' }
  } finally { Pop-Location }
  Get-Process Kontrollzentrale -ErrorAction SilentlyContinue | Where-Object { $_.Path -like "$Target*" } | Stop-Process -Force
  Start-Sleep -Seconds 1
  New-Item -ItemType Directory -Force -Path $Target | Out-Null
  & robocopy (Join-Path $Here 'dist\win-unpacked') $Target /MIR /NFL /NDL /NJH /NJS /NP | Out-Null
  if ($LASTEXITCODE -ge 8) { throw "Kopieren nach $Target fehlgeschlagen" }
  Set-Content -Path $Stamp -Value $Sum -Encoding ascii
  Say "installiert: $Target"
}

$sh = New-Object -ComObject WScript.Shell
foreach ($dir in @([Environment]::GetFolderPath('Desktop'), (Join-Path ([Environment]::GetFolderPath('Programs')) ''))) {
  $lnk = $sh.CreateShortcut((Join-Path $dir 'Kontrollzentrale.lnk'))
  $lnk.TargetPath = $Exe
  $lnk.WorkingDirectory = $Target
  $lnk.Description = 're-env Kontrollzentrale'
  $lnk.Save()
}
Say 'Desktop und Startmenue: Kontrollzentrale'
if ($Open) { Start-Process $Exe }
exit 0
