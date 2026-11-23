param([string]$OutputPath = "", [string]$ReleaseNotes = '支持开机自启并驻留托盘；启动及运行期间自动检查魔塔更新，下载安装校验后重启，保留账号登录与设置。')
$ErrorActionPreference = 'Stop'
$Root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$Version = (Get-Content (Join-Path $Root 'cloud-operator/package.json') -Raw | ConvertFrom-Json).version
$NativeVersion = (Get-Content (Join-Path $Root 'cloud-operator/src-tauri/tauri.conf.json') -Raw | ConvertFrom-Json).version
$CargoVersion = [regex]::Match((Get-Content (Join-Path $Root 'cloud-operator/src-tauri/Cargo.toml') -Raw), '(?m)^version\s*=\s*"([^"]+)"').Groups[1].Value
if ($Version -ne $NativeVersion -or $Version -ne $CargoVersion) { throw '运营端版本不一致，禁止构建' }
$Python=Join-Path $Root '.venv/Scripts/python.exe'
& $Python (Join-Path $Root 'scripts/sync_cloud_operator_web.py')
if ($LASTEXITCODE -ne 0) { throw '运营端共享网页同步失败' }
if (-not $OutputPath) { $OutputPath = Join-Path $Root "release/cloud-operator-$Version" }
$OutputPath = [IO.Path]::GetFullPath($OutputPath)
$env:CARGO_TARGET_DIR = Join-Path $Root '.tmp/workbench-release-target'
Push-Location (Join-Path $Root 'cloud-operator')
try {
    & node (Join-Path $Root 'desktop-workbench/node_modules/@tauri-apps/cli/tauri.js') build --no-bundle -- --locked
    if ($LASTEXITCODE -ne 0) { throw '运营端构建失败' }
} finally { Pop-Location }
$Exe = Join-Path $env:CARGO_TARGET_DIR 'release/minimax-cloud-operator.exe'
New-Item -ItemType Directory -Force -Path $OutputPath | Out-Null
& ISCC.exe /Q ("/DOperatorExe="+$Exe) ("/DOutputPath="+$OutputPath) ("/DSetupVersion="+$Version) (Join-Path $PSScriptRoot 'cloud-operator.iss')
if ($LASTEXITCODE -ne 0) { throw '运营端安装包构建失败' }
$Installer = Join-Path $OutputPath "MiniMax-Studio-Cloud-Operator-Setup-$Version.exe"
$Manifest = [ordered]@{version=$Version;notes=$ReleaseNotes;asset=[ordered]@{
    name=(Split-Path -Leaf $Installer);url="https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/cloud-operator/releases/$Version/$(Split-Path -Leaf $Installer)";
    size=(Get-Item $Installer).Length;sha256=(Get-FileHash $Installer -Algorithm SHA256).Hash.ToLowerInvariant()
}}
[IO.File]::WriteAllText((Join-Path $OutputPath 'latest.json'),($Manifest|ConvertTo-Json -Depth 4),[Text.UTF8Encoding]::new($false))
$Sources=@('cloud-operator/package.json','cloud-operator/package-lock.json','cloud-operator/src-tauri/Cargo.toml','cloud-operator/src-tauri/Cargo.lock','cloud-operator/src-tauri/tauri.conf.json','scripts/installer/cloud-operator.iss','scripts/installer/build_cloud_operator.ps1')
$Sources+=Get-ChildItem (Join-Path $Root 'cloud-operator/src') -File | ForEach-Object { 'cloud-operator/src/'+$_.Name }
$Sources+=Get-ChildItem (Join-Path $Root 'cloud-operator/src-tauri/src') -Filter '*.rs' -File | ForEach-Object { 'cloud-operator/src-tauri/src/'+$_.Name }
$Hashes=[ordered]@{}
foreach ($Source in $Sources) { $Hashes[$Source]=(Get-FileHash (Join-Path $Root $Source) -Algorithm SHA256).Hash.ToLowerInvariant() }
$Receipt=[ordered]@{schema=1;version=$Version;installer=$Manifest.asset;source_sha256=$Hashes}
[IO.File]::WriteAllText((Join-Path $OutputPath 'operator-build-receipt.json'),($Receipt|ConvertTo-Json -Depth 5),[Text.UTF8Encoding]::new($false))
Write-Host "运营端安装包与发布清单已生成：$Installer"
