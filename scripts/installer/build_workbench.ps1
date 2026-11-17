param(
    [string]$OutputPath = "",
    [string]$ModelScopeRepo = "jiangjiang419/minimaxh3",
    [string]$ReleaseNotes = "",
    [ValidateSet('windows','linux')][string]$TargetPlatform = 'windows',
    [string]$LinuxVersion = '0.1.0'
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
& $Python (Join-Path $Root 'scripts\sync_browser_workbench.py')
if ($LASTEXITCODE -ne 0) { throw 'Browser workbench sync failed' }
if ($TargetPlatform -eq 'linux') {
    if (-not $OutputPath) { $OutputPath=Join-Path $Root "release/linux/$LinuxVersion" }
    if (-not $ReleaseNotes) { $ReleaseNotes='Linux服务器独立更新：自动检测、完整升级、空闲重启和失败恢复。' }
    & $Python (Join-Path $Root 'scripts/build_linux_update.py') --output $OutputPath --version $LinuxVersion --notes $ReleaseNotes
    if ($LASTEXITCODE -ne 0) { throw 'Linux完整升级包构建失败' }
    return
}
& $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root
if ($LASTEXITCODE -ne 0) { throw '跨版本自动补齐约束检查失败，已停止构建' }
& $Python (Join-Path $Root 'scripts/verify_workflow_resources.py') --root $Root
if ($LASTEXITCODE -ne 0) { throw '内置工作流资源缺少魔塔来源或引用不可用资源，已停止构建' }
$SetupVersion = (Get-Content (Join-Path $Root "desktop-workbench\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).version
$PackageVersion = (Get-Content (Join-Path $Root "desktop-workbench\package.json") -Raw | ConvertFrom-Json).version
$WorkbenchTitle = (Get-Content (Join-Path $Root "desktop-workbench\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).app.windows[0].title
if ($SetupVersion -ne $PackageVersion -or -not $WorkbenchTitle.EndsWith("v$PackageVersion")) {
    throw '窗口标题、应用版本与页面版本不一致，已停止构建'
}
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
& $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --installer $Installer --output (Join-Path $OutputPath 'h3-build-receipt.json')
if ($LASTEXITCODE -ne 0) { throw '无法生成自动补齐构建凭据，禁止发布此安装包' }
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
