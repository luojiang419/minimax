param(
    [string]$OutputPath = "E:\软件\MiniMax-H3-0.4.1-离线安装包",
    [switch]$ReuseStage,
    [switch]$SkipPanelBuild
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Stage = Join-Path $Root ".tmp\installer-stage"
$Prereqs = Join-Path $Root ".tmp\installer-prereqs"
New-Item -ItemType Directory -Force $Prereqs | Out-Null
$Downloads = @{
    "MicrosoftEdgeWebView2RuntimeInstallerX64.exe" = "https://go.microsoft.com/fwlink/?linkid=2124701"
    "vc_redist.x64.exe" = "https://aka.ms/vc14/vc_redist.x64.exe"
}
foreach ($Name in $Downloads.Keys) {
    $File = Join-Path $Prereqs $Name
    if (-not (Test-Path $File)) {
        & curl.exe -fL --retry 2 -o $File $Downloads[$Name]
        if ($LASTEXITCODE -ne 0) { throw "下载失败：$Name" }
    }
    $Signature = Get-AuthenticodeSignature $File
    if ($Signature.Status -ne "Valid" -or $Signature.SignerCertificate.Subject -notmatch "Microsoft Corporation") {
        throw "Microsoft 安装程序签名验证失败：$Name"
    }
}
if (-not $SkipPanelBuild) {
    Push-Location (Join-Path $Root "control-panel")
    try {
        & npm.cmd run build -- --no-bundle
        if ($LASTEXITCODE -ne 0) { throw "控制面板构建失败" }
    } finally { Pop-Location }
}
if (-not $ReuseStage) {
    & python (Join-Path $PSScriptRoot "stage_runtime.py")
    if ($LASTEXITCODE -ne 0) { throw "运行时整理失败" }
}
if (-not (Test-Path (Join-Path $Stage "runtime\python\python.exe"))) { throw "缺少独立运行时" }
Copy-Item -LiteralPath (Join-Path $Root "control-panel\src-tauri\target\release\minimax-h3-control-panel.exe") -Destination (Join-Path $Stage "MiniMax-H3-Control.exe") -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "model-notices") -Destination $Stage -Recurse -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "NOTICE") -Destination $Stage -Force
New-Item -ItemType Directory -Force $OutputPath | Out-Null
& ISCC.exe /Q ("/DStageDir=" + $Stage) ("/DModelDir=" + (Join-Path $Root "vendor\ComfyUI\models")) ("/DOutputPath=" + $OutputPath) (Join-Path $PSScriptRoot "minimax-h3.iss")
if ($LASTEXITCODE -ne 0) { throw "安装包编译失败" }
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "使用说明.txt") -Destination $OutputPath -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "NOTICE") -Destination $OutputPath -Force
Copy-Item -LiteralPath (Join-Path $PSScriptRoot "model-notices\MiniMax-H3-LICENSE.txt") -Destination $OutputPath -Force
& python (Join-Path $PSScriptRoot "hash_delivery.py") $OutputPath
if ($LASTEXITCODE -ne 0) { throw "校验清单生成失败" }
Write-Host "安装包完成：$OutputPath"
