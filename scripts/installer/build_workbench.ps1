param([string]$OutputPath = "")
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$SetupVersion = (Get-Content (Join-Path $Root "desktop-workbench\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).version
$env:CARGO_TARGET_DIR = Join-Path $Root ".tmp\workbench-release-target"
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release\workbench-upgrade" }
Push-Location (Join-Path $Root "desktop-workbench")
try {
    & npm.cmd run build -- --no-bundle
    if ($LASTEXITCODE -ne 0) { throw "Workbench build failed" }
} finally { Pop-Location }
$Exe = Join-Path $env:CARGO_TARGET_DIR "release\minimax-h3-workbench.exe"
if (-not (Test-Path $Exe)) { throw "Workbench EXE missing" }
New-Item -ItemType Directory -Force $OutputPath | Out-Null
& ISCC.exe /Q ("/DWorkbenchExe=" + $Exe) ("/DProjectRoot=" + $Root) ("/DOutputPath=" + $OutputPath) ("/DSetupVersion=" + $SetupVersion) (Join-Path $PSScriptRoot "workbench-upgrade.iss")
if ($LASTEXITCODE -ne 0) { throw "Workbench installer build failed" }
Write-Host "Installer ready: $OutputPath"
