param(
    [switch]$SkipModels
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Venv = Join-Path $Root ".venv"
$ComfyDir = Join-Path $Root "vendor\ComfyUI"
$KJNodesDir = Join-Path $ComfyDir "custom_nodes\ComfyUI-KJNodes"
$CanvasLoaderSource = Join-Path $Root "comfy_extensions\minimax_canvas_loader"
$CanvasLoaderDir = Join-Path $ComfyDir "custom_nodes\minimax_canvas_loader"
$UnboundedSchedulerSource = Join-Path $Root "comfy_extensions\minimax_unbounded_scheduler"
$UnboundedSchedulerDir = Join-Path $ComfyDir "custom_nodes\minimax_unbounded_scheduler"
$KJNodesCommit = "092ddd7353ecd6ceb31430a79118567f7b97f494"
$KJNodesArchive = "https://codeload.github.com/kijai/ComfyUI-KJNodes/zip/$KJNodesCommit"
$TritonWheelName = "triton_windows-3.6.0.post26-cp312-cp312-win_amd64.whl"
$TritonWheelUri = "https://pypi.tuna.tsinghua.edu.cn/packages/62/1e/8d9814e67ba3f20094cf3c69e7815a491f20beb86469a647550ba86728b0/$TritonWheelName"
$SageAttentionWheelName = "sageattention-2.2.0+cu128torch2.10.0andhigher.post6-cp310-abi3-win_amd64.whl"
$SageAttentionWheelUri = "https://github.com/woct0rdho/SageAttention/releases/download/v2.2.0-windows.post6/sageattention-2.2.0%2Bcu128torch2.10.0andhigher.post6-cp310-abi3-win_amd64.whl"

function Clear-ProxyEnv {
    "HTTP_PROXY","HTTPS_PROXY","ALL_PROXY","http_proxy","https_proxy","all_proxy" | ForEach-Object {
        Remove-Item "Env:\$_" -ErrorAction SilentlyContinue
    }
}

function Download-File {
    param([string]$Uri, [string]$OutFile)

    & curl.exe --fail --location --retry 3 --retry-all-errors --output $OutFile $Uri
    if ($LASTEXITCODE -eq 0) {
        return
    }

    Write-Host "[prepare] 直连下载失败，使用 127.0.0.1:7890 代理重试"
    & curl.exe --fail --location --retry 5 --retry-all-errors --proxy "http://127.0.0.1:7890" --output $OutFile $Uri
    if ($LASTEXITCODE -ne 0) {
        throw "下载失败：$Uri"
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

Write-Host "[prepare] 安装固定版本 KJNodes 与 SageAttention"
if (-not (Test-Path $KJNodesDir)) {
    $KJNodesZip = Join-Path $Root ".tmp\ComfyUI-KJNodes-$KJNodesCommit.zip"
    $KJNodesExtract = Join-Path $Root ".tmp\ComfyUI-KJNodes-$KJNodesCommit"
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $KJNodesZip) | Out-Null
    Download-File -Uri $KJNodesArchive -OutFile $KJNodesZip
    Expand-Archive -LiteralPath $KJNodesZip -DestinationPath $KJNodesExtract -Force
    $ExtractedKJNodes = Join-Path $KJNodesExtract "ComfyUI-KJNodes-$KJNodesCommit"
    Move-Item -LiteralPath $ExtractedKJNodes -Destination $KJNodesDir
}

& $Python -m pip install -r (Join-Path $KJNodesDir "requirements.txt") --index-url $env:PIP_INDEX_URL
$TritonWheel = Join-Path $Root ".tmp\$TritonWheelName"
$SageAttentionWheel = Join-Path $Root ".tmp\$SageAttentionWheelName"
Download-File -Uri $TritonWheelUri -OutFile $TritonWheel
Download-File -Uri $SageAttentionWheelUri -OutFile $SageAttentionWheel
& $Python -m pip install $TritonWheel $SageAttentionWheel
& $Python -c "import sageattention, triton, torch; print('[prepare] sageattention ready, triton', triton.__version__, 'GPU', torch.cuda.get_device_name(0))"

Write-Host "[prepare] 安装 MiniMax 画布自动载入扩展"
New-Item -ItemType Directory -Force -Path $CanvasLoaderDir | Out-Null
Copy-Item -Path (Join-Path $CanvasLoaderSource "*") -Destination $CanvasLoaderDir -Recurse -Force

Write-Host "[prepare] 安装无采样步数上限的 MiniMax Scheduler"
New-Item -ItemType Directory -Force -Path $UnboundedSchedulerDir | Out-Null
Copy-Item -Path (Join-Path $UnboundedSchedulerSource "*") -Destination $UnboundedSchedulerDir -Recurse -Force

New-Item -ItemType Directory -Force -Path (Join-Path $Root "workflows") | Out-Null
$Workflow = Join-Path $Root "workflows\video_minimax_h3_t2v_official.json"
Invoke-WebRequest `
    -Uri "https://raw.githubusercontent.com/Comfy-Org/workflow_templates/main/templates/video_minimax_h3_t2v.json" `
    -OutFile $Workflow `
    -UseBasicParsing

& $Python (Join-Path $Root "scripts\build_sage_canvas_workflow.py")

if (-not $SkipModels) {
    & $Python (Join-Path $Root "scripts\download_h3_models.py")
}

Write-Host ""
Write-Host "[prepare] 完成。启动页面：scripts\start_web.ps1"
