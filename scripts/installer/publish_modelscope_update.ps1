param(
    [string]$RepoId = "jiangjiang419/minimaxh3",
    [string]$OutputPath = ""
)

$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release\workbench-upgrade" }
$ManifestPath = Join-Path $OutputPath "latest.json"
if (-not (Test-Path -LiteralPath $ManifestPath)) { throw "Manifest missing: $ManifestPath" }
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$Installer = Join-Path $OutputPath $Manifest.asset.name
if (-not (Test-Path -LiteralPath $Installer)) { throw "Installer missing: $Installer" }

$ActualSize = (Get-Item -LiteralPath $Installer).Length
$ActualHash = (Get-FileHash -LiteralPath $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
if ($ActualSize -ne $Manifest.asset.size -or $ActualHash -ne $Manifest.asset.sha256) {
    throw "Installer does not match latest.json"
}

$VersionPath = "updates/releases/$($Manifest.version)/$($Manifest.asset.name)"
& modelscope upload $RepoId $Installer $VersionPath --repo-type model --commit-message "release: publish workbench $($Manifest.version)" --endpoint https://modelscope.cn
if ($LASTEXITCODE -ne 0) { throw "ModelScope installer upload failed" }

& modelscope upload $RepoId $ManifestPath "updates/latest.json" --repo-type model --commit-message "release: update latest manifest to $($Manifest.version)" --endpoint https://modelscope.cn
if ($LASTEXITCODE -ne 0) { throw "ModelScope manifest upload failed" }

Write-Host "ModelScope update published: $RepoId v$($Manifest.version)"
