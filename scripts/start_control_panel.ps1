$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Panel = Join-Path $Root "control-panel"

if (-not (Test-Path $Panel)) {
    throw "未找到 control-panel 目录"
}

$env:MINIMAX_ROOT = $Root
Set-Location $Panel
npm run dev
