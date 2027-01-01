# Builds release\meeting-notes-setup-<version>.exe. Needs: uv or Python 3.11, Node.js, Inno Setup 6, and Rust for the first build.
param([string]$Version = "0.8.0", [string]$Cargo = "cargo", [string]$Iscc = "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe")
$ErrorActionPreference = "Stop"
Set-Location $PSScriptRoot
$env:APP_VERSION = $Version
$work = Join-Path $env:TEMP "mn-build"  # short path: bundled files can exceed the 260 character limit
function Invoke-Step([scriptblock]$Step) { & $Step; if ($LASTEXITCODE) { throw "failed: $Step" } }
if (-not (Test-Path .venv)) {
  Invoke-Step { py -3.11 -m venv .venv }
  Invoke-Step { .venv\Scripts\python -m pip install -r requirements.txt pyinstaller==6.22.3 }
}
if (-not (Test-Path web\node_modules)) { Invoke-Step { npm --prefix web ci } }
if (-not (Test-Path engines\tiny\tinyasr.dll)) { & .\installer\tinyasr.ps1 -Cargo $Cargo }
Invoke-Step { npm --prefix web run build }
Invoke-Step { .venv\Scripts\python installer\licenses.py }
Invoke-Step { .venv\Scripts\python -m PyInstaller --noconfirm --log-level WARN --distpath $work\dist --workpath $work\build installer\app.spec }
Invoke-Step { & $Iscc /Qp "/DAppVersion=$Version" "/DDist=$work\dist\meeting-notes" installer\setup.iss }
Get-Item "release\meeting-notes-setup-$Version.exe"
