param(
    [string]$RepoId = 'jiangjiang419/minimaxh3',
    [string]$BundlePath = '',
    [string]$VerificationPath = '',
    [ValidateSet('h3', 'qwen', 'qwen-background','launcher','linux','shot','workflow','moss','minimax-image','creative-tools')][string]$Feature = 'h3'
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
if ($Feature -eq 'moss') {
    $MossManifest=Get-Content (Join-Path $Root 'scripts/moss-dependencies.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $BundlePath) { $BundlePath=Join-Path $Root "outputs/runtime/moss-downloads/$($MossManifest.version)" }
    if (-not $VerificationPath) { $VerificationPath=Join-Path $Root '.tmp/moss-dependencies-verified.json' }
    Push-Location $Root
    try { & $Python -m app.moss_dependencies --root $Root --publish --bundle-dir $BundlePath --repo $RepoId --output $VerificationPath }
    finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw 'MOSS 独立依赖发布或公开完整下载校验失败，禁止发布工作台更新' }
    return
}
if ($Feature -eq 'creative-tools') {
    if ($RepoId -ne 'jiangjiang419/minimaxh3') { throw '创作资源通道固定为 jiangjiang419/minimaxh3' }
    if (-not $VerificationPath) { $VerificationPath=Join-Path $Root '.tmp/creative-tools-resources-verified.json' }
    $CreativeArgs = @('--publish', '--output', $VerificationPath)
    if ($BundlePath) { $CreativeArgs += @('--bundle', $BundlePath) }
    & $Python (Join-Path $Root 'scripts/publish_creative_resources.py') @CreativeArgs
    if ($LASTEXITCODE -ne 0) { throw '局部编辑与片场资源发布或匿名校验失败' }
    return
}
if ($Feature -eq 'shot') {
    if ($RepoId -ne 'jiangjiang419/minimaxh3') { throw '镜头依赖通道固定为 jiangjiang419/minimaxh3' }
    $ShotManifest=Get-Content (Join-Path $Root 'scripts/shot-dependencies.json') -Raw -Encoding UTF8 | ConvertFrom-Json
    if (-not $BundlePath) { $BundlePath=Join-Path $Root "release/shot-deps/$($ShotManifest.version)" }
    if (-not $VerificationPath) { $VerificationPath=Join-Path $Root '.tmp/shot-dependencies-verified.json' }
    & $Python (Join-Path $Root 'scripts/shot_dependencies.py') --publish --bundle $BundlePath --output $VerificationPath
    if ($LASTEXITCODE -ne 0) { throw '镜头依赖发布或公开完整下载校验失败，禁止发布应用更新' }
    return
}
if ($Feature -eq 'linux') {
    if ($RepoId -ne 'jiangjiang419/minimaxh3') { throw 'Linux通道当前固定为jiangjiang419/minimaxh3' }
    $LinuxManifest=Get-Content (Join-Path $Root 'scripts/h3-linux-dependencies.json') -Raw | ConvertFrom-Json
    if (-not $BundlePath) { $BundlePath=Join-Path $Root "release/h3-deps/$($LinuxManifest.version)" }
    if (-not $VerificationPath) { $VerificationPath=Join-Path $Root '.tmp/linux-dependencies-verified.json' }
    & $Python (Join-Path $Root 'scripts/publish_linux_update.py') --dependencies-only --bundle $BundlePath --verification $VerificationPath
    if ($LASTEXITCODE -ne 0) { throw 'Linux依赖发布或匿名校验失败' }
    return
}
$ManifestFile = if ($Feature -eq 'minimax-image') { 'scripts/minimax-image-dependencies.json' } elseif ($Feature -eq 'workflow') { 'scripts/workflow-dependencies.json' } elseif ($Feature -eq 'launcher') { 'scripts/launcher-dependencies.json' } elseif ($Feature -eq 'qwen-background') { 'scripts/qwen21-background-dependencies.json' } elseif ($Feature -eq 'qwen') { 'scripts/qwen21-dependencies.json' } else { 'scripts/h3-dependencies.json' }
$FeatureArgs = if ($Feature -ne 'h3') { @('--feature', $Feature) } else { @() }
$Manifest = Get-Content (Join-Path $Root $ManifestFile) -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $BundlePath) { $BundlePath = Join-Path $Root "release/h3-deps/$($Manifest.version)" }
if (-not $VerificationPath) { $VerificationPath = Join-Path $Root ".tmp/h3-dependencies-$($Manifest.version)-verified.json" }
& $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --publish-dependencies --bundle-dir $BundlePath --repo $RepoId --output $VerificationPath @FeatureArgs
if ($LASTEXITCODE -ne 0) { throw 'H3 依赖发布或公开校验失败；尚未发布应用更新' }
Write-Host "H3 dependency verification: $VerificationPath"
if ($Feature -eq 'h3') {
    & $PSCommandPath -RepoId $RepoId -Feature qwen
    & $Python (Join-Path $Root 'scripts/publish_qwen21_models.py') --output (Join-Path $Root '.tmp/qwen21-models-verified.json')
    if ($LASTEXITCODE -ne 0) { throw '图片模型尚未全部公开可用，禁止发布应用更新' }
    & $PSCommandPath -RepoId $RepoId -Feature qwen-background
}
if ($Feature -eq 'qwen-background') {
    & $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --feature qwen-background --verify-remote --output $VerificationPath
    if ($LASTEXITCODE -ne 0) { throw '透明背景模型或 Python 依赖尚未完整公开可用，禁止发布应用更新' }
}
