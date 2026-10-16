param(
    [string]$RepoId = 'jiangjiang419/minimaxh3',
    [string]$BundlePath = '',
    [string]$VerificationPath = ''
)

$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Python = Join-Path $Root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $Python)) { $Python = 'python' }
$Manifest = Get-Content (Join-Path $Root 'scripts/h3-dependencies.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if (-not $BundlePath) { $BundlePath = Join-Path $Root "release/h3-deps/$($Manifest.version)" }
if (-not $VerificationPath) { $VerificationPath = Join-Path $Root ".tmp/h3-dependencies-$($Manifest.version)-verified.json" }
& $Python (Join-Path $PSScriptRoot 'check_h3_release.py') --root $Root --publish-dependencies --bundle-dir $BundlePath --repo $RepoId --output $VerificationPath
if ($LASTEXITCODE -ne 0) { throw 'H3 依赖发布或公开校验失败；尚未发布应用更新' }
Write-Host "H3 dependency verification: $VerificationPath"
