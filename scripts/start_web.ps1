$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Python = Join-Path $Root ".venv\Scripts\python.exe"
$BundledPython = Join-Path $Root "runtime\python\python.exe"
if (Test-Path $BundledPython) {
    $Python = $BundledPython
    $env:PATH = (Join-Path $Root "runtime\ffmpeg") + ";" + $env:PATH
}
Remove-Item Env:\PYTHONHOME,Env:\PYTHONPATH -ErrorAction SilentlyContinue
$env:PYTHONNOUSERSITE = "1"
$env:MINIMAX_WEB_HOST = "0.0.0.0"

"HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy" | ForEach-Object {
    Remove-Item "Env:\$_" -ErrorAction SilentlyContinue
}

$env:HF_ENDPOINT = "https://hf-mirror.com"
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"

if (-not (Test-Path $Python)) {
    throw "未找到 .venv，请先运行 scripts\prepare_env.ps1"
}

Set-Location $Root
& (Join-Path $Root 'scripts\configure_hardware.ps1') -Root $Root | Out-Null
Write-Host "MiniMax H3 Web: starting (actual address will be printed by the server)"
& $Python -u -X faulthandler -m app.server
exit $LASTEXITCODE
