param(
    [string]$QwenRoot = (Join-Path (Split-Path -Parent $PSScriptRoot) '..\qwen2.1'),
    [int]$WebPort = 7871,
    [int]$ComfyPort = 8190,
    [int]$WorkbenchPort = 7872,
    [switch]$NoBrowser
)
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$ApiPython = Join-Path $ProjectRoot '.venv\Scripts\python.exe'
$DemoRoot = Join-Path $ProjectRoot '.tmp\image-studio-demo'
New-Item -ItemType Directory -Force -Path $DemoRoot | Out-Null
# 不接管原工作台服务或端口；重复启动时复用本脚本创建且已记录的服务。
$StatePath = Join-Path $DemoRoot 'processes.json'
function Ensure-WorkbenchPreview($Recorded) {
    if ($Recorded.workbench_port -eq $WorkbenchPort -and (Get-Process -Id $Recorded.workbench_pid -ErrorAction SilentlyContinue)) {
        $Info = Invoke-RestMethod "http://127.0.0.1:$WorkbenchPort/_demo/info" -TimeoutSec 5
        if ($Info.root -eq $ProjectRoot) { return $Recorded }
        throw '浏览器工作台端口的项目归属不一致。'
    }
    if (Get-NetTCPConnection -LocalPort $WorkbenchPort -State Listen -ErrorAction SilentlyContinue) { throw "工作台演示端口 $WorkbenchPort 已占用，请使用 -WorkbenchPort 指定空闲端口。" }
    $Preview = Start-Process -FilePath $ApiPython -ArgumentList @(
        ('"' + (Join-Path $PSScriptRoot 'serve_image_studio_workbench_demo.py') + '"'), '--upstream', "http://127.0.0.1:$WebPort", '--port', $WorkbenchPort
    ) -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $DemoRoot 'workbench-out.log') -RedirectStandardError (Join-Path $DemoRoot 'workbench-error.log')
    $Recorded | Add-Member -NotePropertyName workbench_pid -NotePropertyValue $Preview.Id -Force
    $Recorded | Add-Member -NotePropertyName workbench_port -NotePropertyValue $WorkbenchPort -Force
    $Recorded | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
    return $Recorded
}
if (Test-Path -LiteralPath $StatePath) {
    $Previous = Get-Content -Raw -LiteralPath $StatePath | ConvertFrom-Json
    if ($Previous.web_port -eq $WebPort -and $Previous.comfy_port -eq $ComfyPort) {
        $Alive = $true
        foreach ($ProcessId in @($Previous.web_pid, $Previous.comfy_pid)) {
            if (-not (Get-Process -Id $ProcessId -ErrorAction SilentlyContinue)) { $Alive = $false }
        }
        if ($Alive) {
            $Probe = Invoke-RestMethod "http://127.0.0.1:$WebPort/api/image-studio/status" -TimeoutSec 10
            if ($Probe.backend_url -ne "http://127.0.0.1:$ComfyPort") { throw '演示地址与已运行服务不一致。' }
            if (-not $Probe.ready) { throw $Probe.message }
            $Previous = Ensure-WorkbenchPreview $Previous
            Write-Host "一体化工作台演示：http://127.0.0.1:$WorkbenchPort/"
            Write-Host "图片创作演示已运行：http://127.0.0.1:$WebPort/image-studio/"
            if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$WorkbenchPort/" }
            return
        }
    }
}
foreach ($Port in @($WebPort, $ComfyPort)) {
    if (Get-NetTCPConnection -LocalPort $Port -State Listen -ErrorAction SilentlyContinue) { throw "端口 $Port 已占用，请指定其他 -WebPort / -ComfyPort；不会停止已有服务。" }
}
$PreparedJson = & $ApiPython (Join-Path $PSScriptRoot 'prepare_image_studio_demo.py') --qwen-root $QwenRoot
if ($LASTEXITCODE -ne 0) { throw '隔离演示后端准备失败。' }
$Prepared = $PreparedJson | ConvertFrom-Json
$Backend = Start-Process -FilePath $Prepared.python -ArgumentList @(
    '-u', ('"' + (Join-Path $Prepared.comfy_dir 'main.py') + '"'), '--listen', '127.0.0.1', '--port', $ComfyPort,
    '--extra-model-paths-config', ('"' + $Prepared.model_paths + '"'), '--output-directory', ('"' + (Join-Path $DemoRoot 'comfy-output') + '"'),
    '--lowvram', '--disable-dynamic-vram', '--disable-async-offload', '--reserve-vram', '2', '--disable-api-nodes', '--disable-auto-launch'
) -WorkingDirectory $Prepared.comfy_dir -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $DemoRoot 'comfy-out.log') -RedirectStandardError (Join-Path $DemoRoot 'comfy-error.log')
$Ready = $false
for ($Attempt = 0; $Attempt -lt 120; $Attempt++) {
    if ($Backend.HasExited) { throw "共用后端启动失败，请检查 $DemoRoot\comfy-error.log" }
    try { $null = Invoke-RestMethod "http://127.0.0.1:$ComfyPort/system_stats" -TimeoutSec 2; $Ready = $true; break } catch { Start-Sleep -Milliseconds 1000 }
}
if (-not $Ready) { throw "共用后端启动超时，请检查 $DemoRoot\comfy-error.log" }
# 环境变量只传给演示 API 子进程，启动后还原本 PowerShell 的环境。
$Overrides = @{
    MINIMAX_COMFY_DIR = $Prepared.comfy_dir; MINIMAX_COMFY_HOST = '127.0.0.1'; MINIMAX_COMFY_PORT = "$ComfyPort";
    MINIMAX_COMFY_INPUT_DIR = (Join-Path $Prepared.comfy_dir 'input'); MINIMAX_COMFY_OUTPUT_DIR = (Join-Path $DemoRoot 'comfy-output');
    MINIMAX_JOB_DATABASE_FILE = (Join-Path $DemoRoot 'video-jobs.sqlite3'); MINIMAX_IMAGE_STUDIO_DIR = (Join-Path $DemoRoot 'images');
    MINIMAX_SERVICE_ENDPOINTS_FILE = (Join-Path $DemoRoot 'service-endpoints.json');
    MINIMAX_ACCELERATION_MODE = 'standard'; MINIMAX_NSFW_ENABLED = 'false'
}
$SavedEnvironment = @{}
try {
    foreach ($Name in $Overrides.Keys) { $SavedEnvironment[$Name] = [Environment]::GetEnvironmentVariable($Name); [Environment]::SetEnvironmentVariable($Name, $Overrides[$Name]) }
    $Web = Start-Process -FilePath $ApiPython -ArgumentList @('-m', 'uvicorn', 'app.server:app', '--host', '127.0.0.1', '--port', $WebPort) -WorkingDirectory $ProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $DemoRoot 'web-out.log') -RedirectStandardError (Join-Path $DemoRoot 'web-error.log')
} finally {
    foreach ($Name in $SavedEnvironment.Keys) { [Environment]::SetEnvironmentVariable($Name, $SavedEnvironment[$Name]) }
}
@{web_pid=$Web.Id;comfy_pid=$Backend.Id;web_port=$WebPort;comfy_port=$ComfyPort} | ConvertTo-Json | Set-Content -LiteralPath $StatePath -Encoding UTF8
for ($Attempt = 0; $Attempt -lt 30; $Attempt++) {
    if ($Web.HasExited) { throw "演示 API 启动失败，请检查 $DemoRoot\web-error.log" }
    try { $State = Invoke-RestMethod "http://127.0.0.1:$WebPort/api/image-studio/status" -TimeoutSec 5; break } catch { Start-Sleep -Milliseconds 1000 }
}
if (-not $State.ready) { throw "图片依赖检查失败：$($State.message)" }
$Recorded = Get-Content -Raw -LiteralPath $StatePath | ConvertFrom-Json
$Recorded = Ensure-WorkbenchPreview $Recorded
Write-Host "一体化工作台演示：http://127.0.0.1:$WorkbenchPort/"
Write-Host "图片创作：http://127.0.0.1:$WebPort/image-studio/"
Write-Host "视频生成：http://127.0.0.1:$WebPort/"
Write-Host "共用 ComfyUI：http://127.0.0.1:$ComfyPort"
Write-Host "API 文档：http://127.0.0.1:$WebPort/docs"
if (-not $NoBrowser) { Start-Process "http://127.0.0.1:$WorkbenchPort/" }
