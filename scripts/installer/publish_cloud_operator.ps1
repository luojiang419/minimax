param([Parameter(Mandatory=$true)][string]$OutputPath)
$ErrorActionPreference = 'Stop'
$Root=Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$ManifestPath = Join-Path $OutputPath 'latest.json'
$Manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
$Installer = Join-Path $OutputPath $Manifest.asset.name
$ExpectedUrl="https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/$($Manifest.version)/$($Manifest.asset.name)"
if ($Manifest.asset.url -ne $ExpectedUrl) { throw '运营端发布地址异常' }
if ((Get-Item $Installer).Length -ne $Manifest.asset.size -or (Get-FileHash $Installer -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Manifest.asset.sha256) { throw '运营端安装包与清单不一致' }
$Receipt=Get-Content (Join-Path $OutputPath 'operator-build-receipt.json') -Raw -Encoding UTF8 | ConvertFrom-Json
if ($Receipt.schema -ne 1 -or $Receipt.version -ne $Manifest.version -or $Receipt.installer.sha256 -ne $Manifest.asset.sha256 -or $Receipt.installer.size -ne $Manifest.asset.size) { throw '运营端构建凭据与清单不一致，禁止发布' }
foreach ($Source in $Receipt.source_sha256.PSObject.Properties) {
    if ((Get-FileHash (Join-Path $Root $Source.Name) -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Source.Value) { throw "构建后源码已变化，禁止发布：$($Source.Name)" }
}
& modelscope upload jiangjiang419/minimaxh3 $Installer "updates/cloud-operator/releases/$($Manifest.version)/$($Manifest.asset.name)" --repo-type model --commit-message "release: cloud operator $($Manifest.version)" --endpoint https://modelscope.cn
if ($LASTEXITCODE -ne 0) { throw '运营端安装包上传失败' }
$Downloaded = Join-Path $OutputPath 'public-verification.exe'
try {
    Invoke-WebRequest -UseBasicParsing -Uri $ExpectedUrl -OutFile $Downloaded -TimeoutSec 120
    if ((Get-Item $Downloaded).Length -ne $Manifest.asset.size -or (Get-FileHash $Downloaded -Algorithm SHA256).Hash.ToLowerInvariant() -ne $Manifest.asset.sha256) { throw '运营端公开下载校验失败，不更新索引' }
    [IO.File]::WriteAllText((Join-Path $OutputPath 'public-verification.json'),([ordered]@{version=$Manifest.version;url=$ExpectedUrl;sha256=$Manifest.asset.sha256;size=$Manifest.asset.size;verified=$true}|ConvertTo-Json),[Text.UTF8Encoding]::new($false))
} finally {
    if (Test-Path -LiteralPath $Downloaded) { Remove-Item -LiteralPath $Downloaded }
}
& modelscope upload jiangjiang419/minimaxh3 $ManifestPath 'updates/cloud-operator/latest.json' --repo-type model --commit-message "release: operator latest $($Manifest.version)" --endpoint https://modelscope.cn
if ($LASTEXITCODE -ne 0) { throw '运营端索引上传失败' }
Write-Host "运营端 $($Manifest.version) 已发布并公开校验"
