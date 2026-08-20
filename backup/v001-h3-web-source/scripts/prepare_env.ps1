param(
    [switch]$SkipModels
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Venv = Join-Path $Root ".venv"
$ComfyDir = Join-Path $Root "vendor\ComfyUI"

function Clear-ProxyEnv {
    "HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy" | ForEach-Object {
        Remove-Item "Env:\$_" -ErrorAction SilentlyContinue
    }
}

Clear-ProxyEnv
$env:HF_ENDPOINT = "https://hf-mirror.com"
$env:PIP_INDEX_URL = "https://pypi.tuna.tsinghua.edu.cn/simple"
$env:PIP_DISABLE_PIP_VERSION_CHECK = "1"

Set-Location $Root

if (-not (Test-Path $Venv)) {
    python -m venv $Venv
}

$Python = Join-Path $Venv "Scripts\python.exe"
& $Python -m pip install --upgrade pip setuptools wheel --index-url $env:PIP_INDEX_URL

if (-not (Test-Path $ComfyDir)) {
    New-Item -ItemType Directory -Force -Path (Join-Path $Root "vendor") | Out-Null
    git clone --depth 1 https://github.com/comfyanonymous/ComfyUI.git $ComfyDir
}
else {
    Push-Location $ComfyDir
    git pull --ff-only
    Pop-Location
}

& $Python -m pip install -r (Join-Path $ComfyDir "requirements.txt") --index-url $env:PIP_INDEX_URL
& $Python -m pip install -r (Join-Path $Root "requirements.txt") --index-url $env:PIP_INDEX_URL

Write-Host "[prepare] 强制安装 CUDA 版 PyTorch"
& $Python -m pip install --force-reinstall torch torchvision torchaudio --index-url "https://download.pytorch.org/whl/cu128"

& $Python -c "import torch; print('[prepare] torch', torch.__version__, 'cuda', torch.version.cuda); assert torch.cuda.is_available(), 'CUDA 版 PyTorch 未正确安装'"

New-Item -ItemType Directory -Force -Path (Join-Path $Root "workflows") | Out-Null
$Workflow = Join-Path $Root "workflows\video_minimax_h3_t2v_official.json"
Invoke-WebRequest `
    -Uri "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/video_minimax_h3_t2v.json" `
    -OutFile $Workflow `
    -UseBasicParsing

if (-not $SkipModels) {
    & $Python (Join-Path $Root "scripts\download_h3_models.py")
}

Write-Host ""
Write-Host "[prepare] 完成。启动页面：scripts\start_web.ps1"
