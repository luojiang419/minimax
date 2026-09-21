param(
    [string]$OutputPath = "",
    [string]$ModelScopeRepo = "jiangjiang419/minimaxh3",
    [string]$ReleaseNotes = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$SetupVersion = (Get-Content (Join-Path $Root "desktop-workbench\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).version
if (-not $ReleaseNotes) { $ReleaseNotes = "MiniMax H3 Workbench $SetupVersion 更新" }
$env:CARGO_TARGET_DIR = Join-Path $Root ".tmp\workbench-release-target"
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release\workbench-upgrade" }
$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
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
$Installer = Join-Path $OutputPath "MiniMax-H3-Workbench-Setup-$SetupVersion.exe"
if (-not (Test-Path -LiteralPath $Installer)) { throw "Workbench installer missing: $Installer" }
$Hash = (Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
$Size = (Get-Item -LiteralPath $Installer).Length
$DownloadUrl = "https://modelscope.cn/models/$ModelScopeRepo/resolve/master/updates/releases/$SetupVersion/$(Split-Path -Leaf $Installer)"
$Manifest = [ordered]@{
    version = $SetupVersion
    notes = $ReleaseNotes
    asset = [ordered]@{
        name = Split-Path -Leaf $Installer
        url = $DownloadUrl
        size = $Size
        sha256 = $Hash
    }
}
$ManifestPath = Join-Path $OutputPath "latest.json"
$ManifestJson = $Manifest | ConvertTo-Json -Depth 4
[System.IO.File]::WriteAllText($ManifestPath, $ManifestJson, [System.Text.UTF8Encoding]::new($false))
Write-Host "Installer ready: $Installer"
Write-Host "Manifest ready: $ManifestPath"
