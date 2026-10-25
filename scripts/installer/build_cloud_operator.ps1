param([string]$OutputPath = "")
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Version = (Get-Content (Join-Path $Root 'cloud-operator/package.json') -Raw | ConvertFrom-Json).version
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release/cloud-operator-$Version" }
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
$env:CARGO_TARGET_DIR = Join-Path $Root '.tmp/workbench-release-target'
Push-Location (Join-Path $Root 'cloud-operator')
try {
    & node (Join-Path $Root 'desktop-workbench/node_modules/@tauri-apps/cli/tauri.js') build --no-bundle -- --locked
    if ($LASTEXITCODE -ne 0) { throw '运营端构建失败' }
} finally { Pop-Location }
$Exe = Join-Path $env:CARGO_TARGET_DIR 'release/minimax-cloud-operator.exe'
New-Item -ItemType Directory -Force -Path $OutputPath | Out-Null
& ISCC.exe /Q ("/DOperatorExe="+$Exe) ("/DOutputPath="+$OutputPath) ("/DSetupVersion="+$Version) (Join-Path $PSScriptRoot 'cloud-operator.iss')
if ($LASTEXITCODE -ne 0) { throw '运营端安装包构建失败' }
$Installer = Join-Path $OutputPath "MiniMax-Studio-Cloud-Operator-Setup-$Version.exe"
$Manifest = [ordered]@{version=$Version;notes='充值即时预分配、自动记账编号与一键实收确认；未到账可追回积分，网页和桌面多端独立在线。';asset=[ordered]@{
    name=(Split-Path -Leaf $Installer);url="https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/$Version/$(Split-Path -Leaf $Installer)";
    size=(Get-Item $Installer).Length;sha256=(Get-FileHash $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
}}
[IO.File]::WriteAllText((Join-Path $OutputPath 'latest.json'),($Manifest|ConvertTo-Json -Depth 4),[Text.UTF8Encoding]::new($false))
Write-Host "运营端安装包与发布清单已生成：$Installer"
