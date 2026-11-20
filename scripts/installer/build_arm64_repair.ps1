param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
$ManifestPath = Join-Path $Root 'scripts/h3-arm64-dependencies.json'
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
foreach ($Spec in @($Manifest.resources) + @($Manifest.wheels) + @($Manifest.support)) {
    $File = Join-Path (Join-Path $OutputPath 'offline') $Spec.name
    if (-not (Test-Path -LiteralPath $File)) { throw "缺少离线资源：$File" }
    if ((Get-Item -LiteralPath $File).Length -ne $Spec.size -or
        (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Spec.sha256) {
        throw "离线资源校验不匹配：$File"
    }
}
& (Join-Path $PSScriptRoot 'build_workbench.ps1') -OutputPath (Join-Path $OutputPath 'application') -ReleaseNotes '创14 N1X ARM64 本地修复候选包；保留0.4.182累计功能，不发布自动更新。'
if ($LASTEXITCODE -ne 0) { throw '标准累计应用构建失败' }
$Application = Join-Path $OutputPath 'application/MiniMax-H3-Workbench-Setup-0.4.182.exe'
& ISCC.exe /Q ("/DProjectRoot=" + $Root) ("/DApplicationInstaller=" + $Application) ("/DOutputPath=" + $OutputPath) (Join-Path $PSScriptRoot 'arm64-repair.iss')
if ($LASTEXITCODE -ne 0) { throw 'ARM64 修复安装器构建失败' }
$Installer = Join-Path $OutputPath 'MiniMax-H3-Creator14-ARM64-Repair-20261120.exe'
$Receipt = [ordered]@{
    schema = 1
    source_commit = (& git -C $Root rev-parse HEAD).Trim()
    baseline_commit = '3d90fa7c6332647845015693f57547dfea164324'
    cumulative_version = '0.4.182'
    dependency_version = $Manifest.version
    dependency_manifest_sha256 = (Get-FileHash -LiteralPath $ManifestPath -Algorithm SHA256).Hash.ToLowerInvariant()
    installer = [ordered]@{name=(Split-Path -Leaf $Installer);size=(Get-Item $Installer).Length;sha256=(Get-FileHash $Installer -Algorithm SHA256).Hash.ToLowerInvariant()}
    application = [ordered]@{name=(Split-Path -Leaf $Application);size=(Get-Item $Application).Length;sha256=(Get-FileHash $Application -Algorithm SHA256).Hash.ToLowerInvariant()}
    offline_resources_verified = $true
    target_hardware_verified = $false
    target_installation_requires = @('native-arm64-cuda', 'h3-node-registration', 'real-h3-video', 'full-video-decode')
    published = $false
}
[IO.File]::WriteAllText((Join-Path $OutputPath 'arm64-repair-build-receipt.json'), ($Receipt | ConvertTo-Json -Depth 8), [Text.UTF8Encoding]::new($false))
Copy-Item -LiteralPath (Join-Path $PSScriptRoot '创14ARM64修复说明.md') -Destination (Join-Path $OutputPath '使用说明.md')
Write-Host "创14 ARM64 修复候选包：$Installer"
Write-Host '请连同 offline 目录一起交付；尚未在 N1X 实机运行。'
