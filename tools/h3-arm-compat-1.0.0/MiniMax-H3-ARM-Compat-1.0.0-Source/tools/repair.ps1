#requires -Version 5.1
<#
.SYNOPSIS
  MiniMax H3 ARM 兼容修复包：恢复补丁文件、清理残留、启动服务并跑最小生成验证。

.DESCRIPTION
  随包的补丁解决 Windows on ARM 上 x64 模拟运行 H3 后端时的已知问题：
  DynamicVRAM 导致 nvcuda64.dll 非法指令、cuDNN SDPA 无法建立执行计划、
  SageAttention 缺少 sm_121 内核、旧后端不认识新启动参数、重复后端占端口、
  以及依赖清单与已装后端不一致导致的反复下载。

.PARAMETER Root
  工作台安装目录；默认依次查找环境变量 MINIMAX_ROOT、D:\MiniMax H3、
  当前用户目录和 Program Files 下的 MiniMax H3。

.PARAMETER Check
  只检查补丁与环境状态，不修改任何文件；需要修复时返回 2。

.PARAMETER VerifyOnly
  不应用补丁，只确保服务在运行并执行最小生成验证。

.PARAMETER Attempts
  最小生成验证最多尝试次数，失败会重启后端再试。

.PARAMETER Rollback
  指定之前生成的备份目录，把补丁文件恢复回去。

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File repair.ps1 -Check

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File repair.ps1 -Root "D:\MiniMax H3" -Attempts 3
#>
param(
    [string]$Root = "",
    [int]$Attempts = 3,
    [switch]$Check,
    [switch]$VerifyOnly,
    [switch]$NoStart,
    [switch]$NoVerify,
    [switch]$SkipDependencies,
    [switch]$Force,
    [string]$Rollback = ""
)

$ErrorActionPreference = 'Stop'
try {
    [Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
    $OutputEncoding = [System.Text.UTF8Encoding]::new($false)
} catch { }

$Payload = Split-Path -Parent $PSScriptRoot
$FilesDir = Join-Path $Payload 'files'
$ManifestPath = Join-Path $Payload 'manifest.json'
$ApplyTool = Join-Path $PSScriptRoot 'apply_arm_compat.py'
$Stamp = Get-Date -Format 'yyyyMMdd-HHmmss'

function Write-Step([string]$Message) { Write-Host "[ARM修复] $Message" -ForegroundColor Cyan }
function Write-Ok([string]$Message) { Write-Host "  √ $Message" -ForegroundColor Green }
function Write-Note([string]$Message) { Write-Host "  - $Message" -ForegroundColor Gray }
function Write-Warn([string]$Message) { Write-Host "  ! $Message" -ForegroundColor Yellow }

function Resolve-InstallRoot {
    param([string]$Candidate)
    if ($Candidate) {
        if (-not (Test-Path -LiteralPath $Candidate)) { throw "安装目录不存在：$Candidate" }
        return (Resolve-Path -LiteralPath $Candidate).Path
    }
    $candidates = @()
    if ($env:MINIMAX_ROOT) { $candidates += $env:MINIMAX_ROOT }
    $candidates += 'D:\MiniMax H3'
    $candidates += (Join-Path $env:LOCALAPPDATA 'Programs\MiniMax H3')
    $candidates += (Join-Path $env:ProgramFiles 'MiniMax H3')
    foreach ($item in $candidates) {
        if ($item -and (Test-Path -LiteralPath (Join-Path $item 'app\server.py'))) {
            return (Resolve-Path -LiteralPath $item).Path
        }
    }
    throw '未找到工作台安装目录，请用 -Root 指定，例如 -Root "D:\MiniMax H3"'
}

function Get-WebPort {
    $file = Join-Path $Root 'outputs\runtime\service-endpoints.json'
    if (Test-Path -LiteralPath $file) {
        try {
            $value = Get-Content -LiteralPath $file -Raw | ConvertFrom-Json
            if ($value.web_port) { return [int]$value.web_port }
        } catch { }
    }
    return 7860
}

function Test-WebReady {
    param([int]$Port)
    $body = & curl.exe -s -m 3 "http://127.0.0.1:$Port/api/status" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $body) { return $false }
    try { return ((ConvertFrom-Json ($body | Out-String)).ready -eq $true) } catch { return $false }
}

function ConvertFrom-ValidationOutput {
    param([string]$Text)
    if (-not $Text) { return $null }
    $index = $Text.LastIndexOf("`n{")
    if ($index -lt 0) { return $null }
    try { return ($Text.Substring($index + 1) | ConvertFrom-Json) } catch { return $null }
}

function Stop-OldServices {
    Push-Location $Root
    try {
        $output = & $Python -m app.service_process --stop-services $Root 2>&1 | Out-String
        if ($LASTEXITCODE -eq 0) {
            Write-Ok ("旧服务已停止：" + $output.Trim())
        } else {
            Write-Warn ("停止旧服务返回 $LASTEXITCODE：" + $output.Trim())
        }
    } finally {
        Pop-Location
    }
    Start-Sleep -Seconds 2
}

function Clear-StaleArtifacts {
    $runtimeDir = Join-Path $Root 'outputs\runtime'
    if (Test-Path -LiteralPath $runtimeDir) {
        Get-ChildItem -LiteralPath $runtimeDir -Directory -Filter 'h3-install-*' -ErrorAction SilentlyContinue |
            ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
        $downloads = Join-Path $runtimeDir 'h3-downloads'
        if (Test-Path -LiteralPath $downloads) {
            Get-ChildItem -LiteralPath $downloads -Recurse -File -Filter '*.part' -ErrorAction SilentlyContinue |
                ForEach-Object { Remove-Item -LiteralPath $_.FullName -Force -ErrorAction SilentlyContinue }
        }
        foreach ($name in 'h3-dependencies.lock', 'comfy-start.lock') {
            Remove-Item -LiteralPath (Join-Path $runtimeDir $name) -Force -ErrorAction SilentlyContinue
        }
    }
    foreach ($folder in 'app', 'comfy_extensions') {
        $path = Join-Path $Root $folder
        if (Test-Path -LiteralPath $path) {
            Get-ChildItem -LiteralPath $path -Recurse -Directory -Filter '__pycache__' -ErrorAction SilentlyContinue |
                ForEach-Object { Remove-Item -LiteralPath $_.FullName -Recurse -Force -ErrorAction SilentlyContinue }
        }
    }
    Write-Ok '清理了残留的临时安装目录、下载分片、锁文件和字节码缓存'
}

function Ensure-Gguf {
    if ($SkipDependencies) { return }
    $ggufNode = Join-Path $Root 'vendor\ComfyUI\custom_nodes\ComfyUI-GGUF'
    if (-not (Test-Path -LiteralPath $ggufNode)) { return }
    & $Python -c "import gguf" 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
        Write-Ok 'gguf 依赖已存在'
        return
    }
    Write-Step '安装 ComfyUI-GGUF 需要的 gguf 包'
    & $Python -m pip install --disable-pip-version-check --no-input 'gguf==0.19.0' -i https://pypi.tuna.tsinghua.edu.cn/simple 2>&1 | Out-String | Write-Note
    if ($LASTEXITCODE -ne 0) {
        Write-Warn 'gguf 安装失败；离线环境可忽略，不影响 H3 视频生成'
    } else {
        Write-Ok 'gguf 已安装'
    }
}

function Test-WebAlive {
    param([int]$Port)
    $body = & curl.exe -s -m 3 "http://127.0.0.1:$Port/api/status" 2>$null
    if ($LASTEXITCODE -ne 0 -or -not $body) { return $false }
    try { $null = ConvertFrom-Json ($body | Out-String); return $true } catch { return $false }
}

function Start-Backend {
    param([int]$Port)
    & curl.exe -s -m 15 -X POST "http://127.0.0.1:$Port/api/comfy/start" 2>$null | Out-Null
    Write-Note '已请求启动生成后端'
}

function Start-ServiceHost {
    param([int]$WebPort)
    if (Test-WebReady -Port $WebPort) {
        Write-Ok "服务与生成后端已在运行：http://127.0.0.1:$WebPort"
        return $WebPort
    }
    if (Test-WebAlive -Port $WebPort) {
        Write-Ok "工作台服务已在运行：http://127.0.0.1:$WebPort"
    } else {
        Write-Step '启动工作台服务'
        $logDir = Join-Path $Root 'logs'
        New-Item -ItemType Directory -Force -Path $logDir | Out-Null
        Start-Process -FilePath $Python -ArgumentList @('-u', '-X', 'faulthandler', '-m', 'app.server') `
            -WorkingDirectory $Root -WindowStyle Hidden `
            -RedirectStandardOutput (Join-Path $logDir 'arm-repair-service.log') `
            -RedirectStandardError (Join-Path $logDir 'arm-repair-service.err.log') | Out-Null
        $deadline = (Get-Date).AddSeconds(120)
        while ((Get-Date) -lt $deadline) {
            Start-Sleep -Seconds 2
            $candidate = Get-WebPort
            if (Test-WebAlive -Port $candidate) { $WebPort = $candidate; break }
        }
        if (-not (Test-WebAlive -Port $WebPort)) {
            throw "工作台服务在 120 秒内没有响应，请查看 $logDir\arm-repair-service.err.log"
        }
        Write-Ok "工作台服务已启动：http://127.0.0.1:$WebPort"
    }
    Write-Step '启动生成后端'
    Start-Backend -Port $WebPort
    $deadline = (Get-Date).AddSeconds(240)
    while ((Get-Date) -lt $deadline) {
        Start-Sleep -Seconds 3
        if (Test-WebReady -Port $WebPort) {
            Write-Ok '生成后端已就绪'
            return $WebPort
        }
    }
    throw '生成后端在 240 秒内没有就绪，请查看 logs\comfyui.log 与 logs\arm-repair-service.err.log'
}

function Invoke-MinimalValidation {
    param([int]$WebPort, [int]$MaxAttempts)
    $validator = Join-Path $Root 'scripts\validate_h3_minimal_generation.py'
    if (-not (Test-Path -LiteralPath $validator)) {
        throw "缺少验证脚本：$validator"
    }
    $reportDir = Join-Path $Root 'outputs\arm-compat'
    New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
    for ($attempt = 1; $attempt -le $MaxAttempts; $attempt++) {
        Write-Step "最小生成验证（第 $attempt/$MaxAttempts 次）"
        $seed = Get-Random -Minimum 1 -Maximum 2000000000
        $logPath = Join-Path $reportDir ("validate-$Stamp-$attempt.log")
        $text = & $Python -u -X utf8 $validator --seed $seed 2>&1 | Tee-Object -FilePath $logPath | Out-String
        $result = ConvertFrom-ValidationOutput -Text $text
        if ($result -and $result.status -eq 'ok') {
            Write-Ok ("验证通过：" + $result.video + "（" + $result.bytes + " 字节，" + $result.duration + " 秒）")
            return $result
        }
        $reason = if ($result -and $result.error) { $result.error } else { '未返回可解析的验证结果' }
        Write-Warn "验证未通过：$reason"
        if ($attempt -lt $MaxAttempts) {
            Write-Note '重启生成后端后重试'
            & curl.exe -s -m 60 -X POST "http://127.0.0.1:$WebPort/api/comfy/restart" 2>$null | Out-Null
            Start-Sleep -Seconds 8
        }
    }
    return $null
}

function Get-EnvironmentFacts {
    $facts = [pscustomobject][ordered]@{
        install_root = $Root
        app_version = (Get-Content -LiteralPath (Join-Path $Root 'config\service-upgrade-version.txt') -Raw -ErrorAction SilentlyContinue)
        native_arch = $env:PROCESSOR_ARCHITECTURE
        web_port = (Get-WebPort)
        python_probe = ''
    }
    $probe = & $Python -c "import platform,torch,sys;print('|'.join([platform.machine(),sys.version.split()[0],torch.__version__,str(torch.cuda.is_available()),torch.cuda.get_device_name(0) if torch.cuda.is_available() else '']))" 2>&1 | Out-String
    $facts.python_probe = $probe.Trim()
    return $facts
}

function Save-Summary {
    param([string]$Name, [System.Collections.Specialized.OrderedDictionary]$Fields)
    $reportDir = Join-Path $Root 'outputs\arm-compat'
    New-Item -ItemType Directory -Force -Path $reportDir | Out-Null
    $path = Join-Path $reportDir ("$Name-$Stamp.txt")
    $lines = foreach ($key in $Fields.Keys) { "$key=$($Fields[$key])" }
    $lines | Set-Content -LiteralPath $path -Encoding UTF8
    return $path
}

# ---------------------------------------------------------------------------
$Root = Resolve-InstallRoot -Candidate $Root
$Python = Join-Path $Root 'runtime\python\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { throw "安装目录缺少运行时：$Python" }
if (-not (Test-Path -LiteralPath (Join-Path $Root 'app\server.py'))) { throw "安装目录不完整：$Root" }
if (-not (Test-Path -LiteralPath $ManifestPath)) { throw "修复包缺少清单：$ManifestPath" }
$manifest = Get-Content -LiteralPath $ManifestPath -Raw | ConvertFrom-Json
Write-Step ("MiniMax H3 ARM 兼容修复 " + $manifest.version + " → " + $Root)

if ($Rollback) {
    Write-Step "回滚补丁：$Rollback"
    & $Python $ApplyTool --root $Root --rollback $Rollback
    exit $LASTEXITCODE
}

if ($Check -or $VerifyOnly) {
    Write-Step '环境信息'
    $facts = Get-EnvironmentFacts
    $facts.PSObject.Properties | ForEach-Object { Write-Note ($_.Name + ': ' + $_.Value) }
    $checkReport = Join-Path $Root ("outputs\arm-compat\check-apply-$Stamp.json")
    & $Python $ApplyTool --root $Root --files $FilesDir --manifest $ManifestPath --check --report $checkReport | Out-Null
    $checkCode = $LASTEXITCODE
    $checkResult = Get-Content -LiteralPath $checkReport -Raw | ConvertFrom-Json
    if ($checkResult.status -eq 'current') {
        Write-Ok '补丁文件完整'
    } else {
        Write-Warn ('需要修复：' + (($checkResult.files | Where-Object { $_.action -ne 'unchanged' } | ForEach-Object { $_.path + '(' + $_.action + ')' }) -join ', '))
    }
    if ($checkResult.app_version_mismatch) {
        Write-Warn "安装版本与修复包目标版本不一致：$($checkResult.app_version) vs $($manifest.app_version)"
    }
    if ($VerifyOnly) {
        if ($NoVerify) { exit 0 }
        $port = Start-ServiceHost -WebPort (Get-WebPort)
        $result = Invoke-MinimalValidation -WebPort $port -MaxAttempts $Attempts
        $summary = [ordered]@{
            status = $(if ($result) { 'ok' } else { 'failed' })
            mode = 'verify-only'
            root = $Root
            app_version = $facts.app_version
            python_probe = $facts.python_probe
            web_port = $port
            verify_status = $(if ($result) { $result.status } else { 'failed' })
            verify_video = $(if ($result) { $result.video })
            verify_bytes = $(if ($result) { $result.bytes })
            verify_duration = $(if ($result) { $result.duration })
        }
        $reportPath = Save-Summary -Name 'verify' -Fields $summary
        if ($result) { Write-Ok "报告：$reportPath"; exit 0 }
        Write-Warn "报告：$reportPath"
        exit 1
    }
    $summary = [ordered]@{
        status = $checkResult.status
        mode = 'check'
        root = $Root
        app_version = $checkResult.app_version
        python_probe = $facts.python_probe
        web_port = $facts.web_port
        app_version_mismatch = $checkResult.app_version_mismatch
        pending = (($checkResult.files | Where-Object { $_.action -ne 'unchanged' } | ForEach-Object { $_.path + '(' + $_.action + ')' }) -join ', ')
    }
    $reportPath = Save-Summary -Name 'check' -Fields $summary
    Write-Note "报告：$reportPath"
    exit $checkCode
}

# 正式修复
Stop-OldServices
Clear-StaleArtifacts

$backupDir = Join-Path $Root ("outputs\arm-compat\backup-$Stamp")
$applyReport = Join-Path $Root ("outputs\arm-compat\apply-$Stamp.json")
Write-Step '应用 ARM 兼容补丁'
$applyArgs = @($ApplyTool, '--root', $Root, '--files', $FilesDir, '--manifest', $ManifestPath,
               '--backup-dir', $backupDir, '--report', $applyReport)
if ($Force) { $applyArgs += '--force' }
$applyOutput = & $Python @applyArgs 2>&1 | Out-String
if ($LASTEXITCODE -ne 0) {
    Write-Warn ('补丁应用失败：' + $applyOutput.Trim())
    Write-Note "如有旧服务，可用 -VerifyOnly 重新验证；回滚：-Rollback `"$backupDir`""
    exit 1
}
$apply = Get-Content -LiteralPath $applyReport -Raw | ConvertFrom-Json
Write-Ok ("文件已处理：新建 " + $apply.counts.created + "，替换 " + $apply.counts.replaced + "，已是目标版本 " + $apply.counts.unchanged)
Write-Note ("备份：$backupDir")

Ensure-Gguf

$exitCode = 0
$verification = $null
try {
    if (-not $NoStart) {
        $webPort = Start-ServiceHost -WebPort (Get-WebPort)
        if (-not $NoVerify) {
            $verification = Invoke-MinimalValidation -WebPort $webPort -MaxAttempts $Attempts
            if (-not $verification) { $exitCode = 1 }
        }
    }
} catch {
    Write-Warn $_.Exception.Message
    $exitCode = 1
}

$envFacts = Get-EnvironmentFacts
$summary = [ordered]@{
    status = $(if ($exitCode -eq 0 -and ($NoVerify -or $verification)) { 'ok' } else { 'failed' })
    mode = 'repair'
    root = $Root
    app_version = $envFacts.app_version
    python_probe = $envFacts.python_probe
    web_port = $envFacts.web_port
    created = $apply.counts.created
    replaced = $apply.counts.replaced
    unchanged = $apply.counts.unchanged
    backup_dir = $backupDir
    verify_status = $(if ($verification) { $verification.status } else { 'skipped' })
    verify_video = $(if ($verification) { $verification.video })
    verify_bytes = $(if ($verification) { $verification.bytes })
    verify_duration = $(if ($verification) { $verification.duration })
    exit_code = $exitCode
}
$reportPath = Save-Summary -Name 'report' -Fields $summary
Write-Step '修复结果'
if ($exitCode -eq 0) {
    Write-Ok "完成：服务与最小生成验证均可用"
    if ($verification) { Write-Ok ("示例视频：" + $verification.video) }
} else {
    Write-Warn "未通过：请查看 $reportPath 和 logs\arm-repair-service.err.log"
}
Write-Note "报告：$reportPath"
if (-not $NoStart) { Write-Note ("服务地址：http://127.0.0.1:" + (Get-WebPort)) }
exit $exitCode
