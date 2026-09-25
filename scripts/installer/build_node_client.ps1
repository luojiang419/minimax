param([string]$OutputPath = '')

$ErrorActionPreference = 'Stop'
$projectRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$version = (Get-Content (Join-Path $projectRoot 'desktop-workbench/src-tauri/tauri.conf.json') -Raw | ConvertFrom-Json).version
if (-not $OutputPath) { $OutputPath = Join-Path $projectRoot 'release/compute-node-client' }
$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
$env:CARGO_TARGET_DIR = Join-Path $projectRoot '.tmp/node-client-target'
Push-Location (Join-Path $projectRoot 'desktop-workbench')
try {
    & npm.cmd run build -- --no-bundle
    if ($LASTEXITCODE -ne 0) { throw '节点客户端构建失败' }
} finally { Pop-Location }
$binary = Join-Path $env:CARGO_TARGET_DIR 'release/minimax-h3-workbench.exe'
if (-not (Test-Path -LiteralPath $binary)) { throw '节点客户端 EXE 不存在' }
$compiler = Get-Command ISCC.exe -ErrorAction SilentlyContinue
if (-not $compiler) { throw '未找到 Inno Setup ISCC.exe' }
New-Item -ItemType Directory -Force $OutputPath | Out-Null
& $compiler.Source /Q ("/DWorkbenchExe=$binary") ("/DOutputPath=$OutputPath") ("/DSetupVersion=$version") (Join-Path $PSScriptRoot 'compute-node-client.iss')
if ($LASTEXITCODE -ne 0) { throw '节点客户端安装包构建失败' }
Write-Host "节点客户端安装包：$(Join-Path $OutputPath "MiniMax-H3-Node-Client-Setup-$version.exe")"
