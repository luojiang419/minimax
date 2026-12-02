param([string]$OutputDirectory = (Join-Path $PSScriptRoot '../../../release'))

$ErrorActionPreference = 'Stop'
$compiler = Join-Path $env:WINDIR 'Microsoft.NET/Framework/v4.0.30319/csc.exe'
$output = Join-Path (New-Item -ItemType Directory -Force -Path $OutputDirectory).FullName 'MiniMax-H3-Repair-Navigation.exe'
& $compiler /nologo /target:exe /optimize+ /platform:anycpu /codepage:65001 "/out:$output" /reference:System.Web.Extensions.dll /reference:System.Windows.Forms.dll (Join-Path $PSScriptRoot 'RepairNavigation.cs')
if ($LASTEXITCODE -ne 0) { throw "编译失败，退出码 $LASTEXITCODE" }
Get-FileHash -LiteralPath $output -Algorithm SHA256
