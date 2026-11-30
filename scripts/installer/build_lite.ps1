param([string]$OutputPath = '')
$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $OutputPath) { $OutputPath = Join-Path $projectRoot 'release/lite' }
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
$target = Join-Path $projectRoot '.tmp/lite-target'
$oldTarget = $env:CARGO_TARGET_DIR
try {
    $env:CARGO_TARGET_DIR = $target
    Push-Location (Join-Path $projectRoot 'desktop-workbench/ai-set')
    try {
        if (-not (Test-Path node_modules/.bin/esbuild.cmd)) {
            & npm.cmd ci
            if ($LASTEXITCODE -ne 0) { throw '片场构建工具安装失败' }
        }
        & npm.cmd run build -- --lite
        if ($LASTEXITCODE -ne 0) { throw 'Lite 片场资源构建失败' }
    } finally { Pop-Location }
    & python (Join-Path $projectRoot 'scripts/sync_browser_workbench.py')
    if ($LASTEXITCODE -ne 0) { throw '工作台资源同步失败' }
    Push-Location (Join-Path $projectRoot 'desktop-workbench')
    try {
        if (-not (Test-Path node_modules/.bin/tauri.cmd)) {
            & npm.cmd ci
            if ($LASTEXITCODE -ne 0) { throw 'Lite 构建工具安装失败' }
        }
        & npm.cmd run build:lite
        if ($LASTEXITCODE -ne 0) { throw 'Lite 构建失败' }
    } finally { Pop-Location }
    New-Item -ItemType Directory -Force $OutputPath | Out-Null
    $binary = Join-Path $OutputPath 'MiniMax-Lite.exe'
    Copy-Item -LiteralPath (Join-Path $target 'release/minimax-h3-workbench.exe') -Destination $binary -Force
    $version = (Get-Content (Join-Path $projectRoot 'desktop-workbench/package.json') -Raw | ConvertFrom-Json).version
    $compiler = (Get-Command ISCC.exe).Source
    & $compiler /Q ("/DWorkbenchExe=$binary") ("/DOutputPath=$OutputPath") ("/DSetupVersion=$version") (Join-Path $PSScriptRoot 'lite.iss')
    if ($LASTEXITCODE -ne 0) { throw 'Lite 安装器构建失败' }
    $files = @{}
    $frontendRoot = Join-Path $projectRoot 'desktop-workbench/lite-dist'
    Get-ChildItem -LiteralPath $frontendRoot -File -Recurse | ForEach-Object {
        $files[[IO.Path]::GetRelativePath($frontendRoot,$_.FullName).Replace('\','/')] = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $installer = Join-Path $OutputPath "MiniMax-Lite-Setup-$version.exe"
    $sourceHashes = @{}
    foreach ($relative in @('desktop-workbench/src-tauri/build.rs','desktop-workbench/src-tauri/src/updater.rs','desktop-workbench/src-tauri/src/updater_session.rs','desktop-workbench/src-tauri/src/lite.rs','desktop-workbench/src-tauri/tauri.lite.conf.json','desktop-workbench/src-tauri/Cargo.toml','desktop-workbench/scripts/build-lite.mjs','desktop-workbench/lite/bridge.js','desktop-workbench/lite/lite.css','scripts/installer/build_lite.ps1','scripts/installer/lite.iss')) {
        $sourceHashes[$relative] = (Get-FileHash (Join-Path $projectRoot $relative) -Algorithm SHA256).Hash.ToLowerInvariant()
    }
    $manifest = [ordered]@{
        version = $version
        notes = '修复服务器已有超分成片识别，生成页支持原片与超分切换，作品卡片标注已有超分及超分成片。'
        asset = [ordered]@{
            name = [IO.Path]::GetFileName($installer)
            url = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/lite/releases/$version/$([IO.Path]::GetFileName($installer))"
            size = (Get-Item $installer).Length
            sha256 = (Get-FileHash $installer -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    }
    [IO.File]::WriteAllText((Join-Path $OutputPath 'latest.json'), ($manifest | ConvertTo-Json -Depth 5), [Text.UTF8Encoding]::new($false))
    $receipt = [ordered]@{
        schema = 1; edition = 'lite'; version = $version
        source_sha256 = $sourceHashes
        source = (& git -C $projectRoot rev-parse HEAD)
        frontend = $files
        executable_sha256 = (Get-FileHash -LiteralPath $binary -Algorithm SHA256).Hash.ToLowerInvariant()
        installer_sha256 = (Get-FileHash -LiteralPath $installer -Algorithm SHA256).Hash.ToLowerInvariant()
        installer_size = (Get-Item -LiteralPath $installer).Length
    }
    & python (Join-Path $PSScriptRoot 'build_lite_server_patch.py') --output (Join-Path $OutputPath "MiniMax-Lite-Server-Adapter-$version.zip")
    if ($LASTEXITCODE -ne 0) { throw 'Lite 服务器适配包构建失败' }
    $receipt | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $OutputPath 'lite-build-receipt.json') -Encoding utf8
    Get-FileHash -LiteralPath $binary,$installer -Algorithm SHA256
} finally { $env:CARGO_TARGET_DIR = $oldTarget }
