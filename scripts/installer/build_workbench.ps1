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
$DramaSource = Join-Path $Root "LocalMiniDrama"
$DramaStage = Join-Path $Root ".tmp\local-drama-runtime"
$NodeExe = Join-Path ${env:ProgramFiles} "nodejs\node.exe"
if (-not (Test-Path (Join-Path $DramaSource "backend-node\src\server.js"))) { throw "LocalMiniDrama 后端源码缺失" }
if (-not (Test-Path (Join-Path $DramaSource "backend-node\node_modules\better-sqlite3"))) { throw "LocalMiniDrama 后端依赖缺失，请先安装依赖" }
if (-not (Test-Path (Join-Path $DramaSource "frontweb\dist\index.html"))) { throw "LocalMiniDrama 前端构建缺失，请先运行 frontweb 的 npm run build" }
if (-not (Test-Path $NodeExe)) { throw "未找到用于内置运行时的 Node.js：$NodeExe" }
Remove-Item -LiteralPath $DramaStage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $DramaStage | Out-Null
Copy-Item (Join-Path $DramaSource "backend-node\src") (Join-Path $DramaStage "backend") -Recurse
Copy-Item (Join-Path $DramaSource "backend-node\configs") (Join-Path $DramaStage "backend\configs") -Recurse
Copy-Item (Join-Path $DramaSource "backend-node\migrations") (Join-Path $DramaStage "migrations") -Recurse
Copy-Item (Join-Path $DramaSource "backend-node\node_modules") (Join-Path $DramaStage "backend\node_modules") -Recurse
Copy-Item (Join-Path $DramaSource "frontweb\dist") (Join-Path $DramaStage "frontweb\dist") -Recurse
New-Item -ItemType Directory -Force (Join-Path $DramaStage "runtime") | Out-Null
Copy-Item $NodeExe (Join-Path $DramaStage "runtime\node.exe")
if (-not (Test-Path (Join-Path $DramaStage "runtime\node.exe"))) { throw "LocalMiniDrama 运行时整理失败" }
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
