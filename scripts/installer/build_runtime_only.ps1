param(
    [string]$StagePath = "",
    [string]$OutputPath = "",
    [switch]$AuxiliaryOnly
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Version = (Get-Content (Join-Path $Root "desktop-workbench\src-tauri\tauri.conf.json") -Raw | ConvertFrom-Json).version
if (-not $StagePath) { $StagePath = Join-Path $Root ".tmp\installer-stage-runtime-$Version" }
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release\customer-runtime-$Version" }
$StagePath = [System.IO.Path]::GetFullPath($StagePath)
$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
$WorkbenchExe = Join-Path $Root ".tmp\workbench-release-target\release\minimax-h3-workbench.exe"
& python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --stage $StagePath
if ($LASTEXITCODE -ne 0) { throw '运行时暂存的自动补齐文件缺失或过期，请重新暂存' }

$RequiredFiles = @(
    (Join-Path $StagePath "runtime\python\python.exe"),
    (Join-Path $StagePath "runtime\ffmpeg\ffmpeg.exe")
)
if (-not $AuxiliaryOnly) {
    $RequiredFiles += (Join-Path $StagePath "vendor\clone-llama\llama-server.exe")
    $RequiredFiles += $WorkbenchExe
}
foreach ($Required in $RequiredFiles) {
    if (-not (Test-Path -LiteralPath $Required -PathType Leaf)) { throw "缺少运行时文件：$Required" }
}
if (Test-Path -LiteralPath (Join-Path $StagePath "vendor\ComfyUI\models\diffusion_models\minimax_h3_ref2va_pruned_int8_convrot.safetensors")) {
    throw "暂存目录意外包含 21GB Ref2VA 权重"
}
if (Test-Path -LiteralPath (Join-Path $StagePath "vendor\ComfyUI\models\controlnet\minimax_h3_fun_controlnet_union_pruned_bf16.safetensors")) {
    throw "暂存目录意外包含 4GB 结构控制权重；请使用 --omit-control-model 重新暂存"
}

if (-not $AuxiliaryOnly) { Copy-Item -LiteralPath $WorkbenchExe -Destination (Join-Path $StagePath "MiniMax-H3-Workbench.exe") -Force }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "model-notices") -Destination $StagePath -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "NOTICE") -Destination $StagePath -Force
if ($AuxiliaryOnly) { $Readme = Join-Path $PSScriptRoot "辅助运行时使用说明.txt" }
else { $Readme = Join-Path $PSScriptRoot "运行时包使用说明.txt" }
Copy-Item -LiteralPath $Readme -Destination (Join-Path $StagePath "使用说明.txt") -Force
New-Item -ItemType Directory -Force $OutputPath | Out-Null

$Defines = @('/DRuntimeOnly=1', '/DNoModels=1')
if ($AuxiliaryOnly) { $Defines += '/DAuxiliaryOnly=1' }
& ISCC.exe /Q @Defines ("/DStageDir=" + $StagePath) ("/DOutputPath=" + $OutputPath) ("/DSetupVersion=" + $Version) (Join-Path $PSScriptRoot "minimax-h3.iss")
if ($LASTEXITCODE -ne 0) { throw "运行时安装包编译失败" }
Copy-Item -LiteralPath $Readme -Destination (Join-Path $OutputPath "使用说明.txt") -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "THIRD_PARTY_NOTICES.md") -Destination $OutputPath -Force
& python (Join-Path $PSScriptRoot "hash_delivery.py") $OutputPath
if ($LASTEXITCODE -ne 0) { throw "校验清单生成失败" }
if ($AuxiliaryOnly) {
    & python (Join-Path $PSScriptRoot "aux_runtime_manifest.py") $OutputPath $Version
    if ($LASTEXITCODE -ne 0) { throw "魔塔下载清单生成失败" }
}
Write-Host "运行时安装包完成：$OutputPath"
