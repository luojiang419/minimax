param(
    [string]$RepoId = "jiangjiang419/minimaxh3",
    [string]$OutputPath = "",
    [switch]$UseGitUpload,
    [ValidateSet('windows','linux')][string]$TargetPlatform = 'windows'
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if ($TargetPlatform -eq 'linux') {
    if (-not $OutputPath) { throw '请指定已验证的Linux构建目录' }
    if ($RepoId -ne 'jiangjiang419/minimaxh3') { throw 'Linux通道当前固定为jiangjiang419/minimaxh3' }
    & (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -Feature linux -RepoId $RepoId
    $LinuxPython=Join-Path $Root '.venv/Scripts/python.exe'
    if (-not (Test-Path -LiteralPath $LinuxPython)) { $LinuxPython='python' }
    & $LinuxPython (Join-Path $Root 'scripts/publish_linux_update.py') --output $OutputPath --dependency-verification (Join-Path $Root '.tmp/linux-dependencies-verified.json')
    if ($LASTEXITCODE -ne 0) { throw 'Linux更新发布失败，latest未确认生效' }
    return
}
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release\workbench-upgrade" }
$OutputPath = [System.IO.Path]::GetFullPath($OutputPath)
$ManifestPath = Join-Path $OutputPath "latest.json"
if (-not (Test-Path -LiteralPath $ManifestPath)) { throw "Manifest missing: $ManifestPath" }
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$Installer = Join-Path $OutputPath $Manifest.asset.name
if (-not (Test-Path -LiteralPath $Installer)) { throw "Installer missing: $Installer" }
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
$Receipt = Join-Path $OutputPath 'h3-build-receipt.json'
if (-not (Test-Path -LiteralPath $Receipt)) { throw '缺少自动补齐构建凭据，请使用 build_workbench.ps1 重新构建，禁止发布旧包' }
& $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --receipt $Receipt --installer $Installer
if ($LASTEXITCODE -ne 0) { throw '安装包或依赖清单与构建凭据不一致，已停止发布' }
$Build = Get-Content -LiteralPath $Receipt -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Build.app_version -ne $Manifest.version) { throw '更新清单版本与构建版本不一致，已停止发布' }

$ActualSize = (Get-Item -LiteralPath $Installer).Length
$ActualHash = (Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualSize -ne $Manifest.asset.size -or $ActualHash -ne $Manifest.asset.sha256) {
    throw "Installer does not match latest.json"
}

# 跨版本完整依赖必须先公开可用；已发布且内容相同的依赖只校验、不重传。
& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -Feature creative-tools -VerificationPath (Join-Path $OutputPath 'creative-tools-resources-verification.json')
& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -VerificationPath (Join-Path $OutputPath 'h3-dependencies-verification.json')
& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -Feature shot -VerificationPath (Join-Path $OutputPath 'shot-dependencies-verification.json')
& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -Feature workflow -VerificationPath (Join-Path $OutputPath 'workflow-dependencies-verification.json')
& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -Feature moss -VerificationPath (Join-Path $OutputPath 'moss-dependencies-verification.json')
if ($LASTEXITCODE -ne 0) { throw 'MOSS 完整依赖未公开验证，禁止发布工作台更新' }

& (Join-Path $PSScriptRoot 'publish_h3_dependencies.ps1') -RepoId $RepoId -Feature minimax-image -VerificationPath (Join-Path $OutputPath 'minimax-image-dependencies-verification.json')
if ($LASTEXITCODE -ne 0) { throw 'MiniMax Image依赖未公开验证' }
& $Python (Join-Path $Root 'scripts/verify_minimax_image_models.py')
if ($LASTEXITCODE -ne 0) { throw 'MiniMax Image模型未公开验证' }
& $Python (Join-Path $Root 'scripts/publish_dlss5_manifest.py') --repo $RepoId --output (Join-Path $OutputPath 'dlss5-dependencies-verification.json') --publish
if ($LASTEXITCODE -ne 0) { throw 'DLSS 5 魔塔依赖或清单校验未通过，禁止发布更新' }
& $Python (Join-Path $Root 'scripts/verify_workflow_resources.py') --root $Root --verify-remote --output (Join-Path $OutputPath 'workflow-resources-verification.json')
if ($LASTEXITCODE -ne 0) { throw '工作流模型与依赖尚未全部公开可下载，禁止发布安装包或更新 latest.json' }
& $Python (Join-Path $Root 'scripts/publish_assistant_gpu_runtime.py') --output (Join-Path $OutputPath 'assistant-gpu-runtime-verification.json')
if ($LASTEXITCODE -ne 0) { throw 'RTX 助手运行时未通过公开下载校验，禁止发布安装包或更新 latest.json' }

$VersionPath = "updates/releases/$($Manifest.version)/$($Manifest.asset.name)"
if ($UseGitUpload) {
    # 独立稀疏检出仅写本次版本文件，沿用魔塔 Git 凭据和非强制推送。
    $checkout = Join-Path $OutputPath ('modelscope-git-' + [guid]::NewGuid().ToString('N'))
    & git clone --no-checkout --filter=blob:none --depth=1 --branch master "https://modelscope.cn/$RepoId.git" $checkout
    if ($LASTEXITCODE) { throw '无法读取魔塔发布基线' }
    Push-Location -LiteralPath $checkout
    try {
        & git sparse-checkout set --no-cone '/.gitattributes' '/updates/latest.json' "/$VersionPath"
        if ($LASTEXITCODE) { throw '魔塔稀疏检出失败' }
        & git checkout master
        if ($LASTEXITCODE) { throw '无法检出魔塔发布分支' }
        $prior = Get-Content -Raw -Encoding UTF8 -LiteralPath 'updates/latest.json' | ConvertFrom-Json
        if ([version]$prior.version -ge [version]$Manifest.version -or (Test-Path -LiteralPath $VersionPath)) {
            throw '魔塔当前版本或已存在的安装包与新发布冲突'
        }
        & git lfs install --local
        if ($LASTEXITCODE) { throw '魔塔 Git LFS 初始化失败' }
        & git lfs track --filename $VersionPath
        if ($LASTEXITCODE) { throw '无法设置安装包 LFS 路径' }
        New-Item -ItemType Directory -Force (Split-Path -Parent $VersionPath) | Out-Null
        Copy-Item -LiteralPath $Installer -Destination $VersionPath
        & git add -- .gitattributes $VersionPath
        if ($LASTEXITCODE) { throw '无法暂存魔塔安装包' }
        & git commit -m "release: publish workbench $($Manifest.version)"
        if ($LASTEXITCODE) { throw '魔塔安装包提交失败' }
        & git push origin HEAD:master
        if ($LASTEXITCODE) { throw '魔塔安装包推送失败' }
    } finally { Pop-Location }
} else {
    & modelscope upload $RepoId $Installer $VersionPath --repo-type model --commit-message "release: publish workbench $($Manifest.version)" --endpoint https://modelscope.cn
    if ($LASTEXITCODE -ne 0) { throw "ModelScope installer upload failed" }
}

# 先确认匿名客户端下载的版本包与本地一致，再让自动更新通道指向它。
$PublicInstaller = Join-Path $OutputPath 'public-installer-verification.exe'
try {
    Invoke-WebRequest -UseBasicParsing -Uri $Manifest.asset.url -OutFile $PublicInstaller -TimeoutSec 120
    $PublicSize = (Get-Item -LiteralPath $PublicInstaller).Length
    $PublicHash = (Get-FileHash -LiteralPath $PublicInstaller -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($PublicSize -ne $ActualSize -or $PublicHash -ne $ActualHash) {
        throw '公开安装包大小或 SHA-256 与本地不同，已停止更新 latest.json'
    }
    $Verification = [ordered]@{ version = $Manifest.version; url = $Manifest.asset.url; size = $PublicSize; sha256 = $PublicHash; verified = $true }
    [System.IO.File]::WriteAllText((Join-Path $OutputPath 'public-installer-verification.json'), ($Verification | ConvertTo-Json), [System.Text.UTF8Encoding]::new($false))
} finally {
    if (Test-Path -LiteralPath $PublicInstaller) { Remove-Item -LiteralPath $PublicInstaller }
}

if ($UseGitUpload) {
    Copy-Item -LiteralPath $ManifestPath -Destination (Join-Path $checkout 'updates/latest.json')
    & git -C $checkout add -- updates/latest.json
    if ($LASTEXITCODE) { throw '无法暂存魔塔更新索引' }
    & git -C $checkout commit -m "release: update latest manifest to $($Manifest.version)"
    if ($LASTEXITCODE) { throw '魔塔更新索引提交失败' }
    & git -C $checkout push origin HEAD:master
    if ($LASTEXITCODE) { throw '魔塔更新索引推送失败' }
} else {
    & modelscope upload $RepoId $ManifestPath "updates/latest.json" --repo-type model --commit-message "release: update latest manifest to $($Manifest.version)" --endpoint https://modelscope.cn
    if ($LASTEXITCODE -ne 0) { throw "ModelScope manifest upload failed" }
}

Write-Host "ModelScope update published: $RepoId v$($Manifest.version)"
