$ErrorActionPreference='Stop'
$installRoot='F:\app\minimax'
$target=Join-Path $installRoot 'MiniMax-H3-Workbench.exe'
$built=Join-Path $installRoot '.tmp/release355/source/.tmp/workbench-release-target/release/minimax-h3-workbench.exe'
$stage=Join-Path $installRoot '.tmp/local356/workbench-staged.exe'
$backup=Join-Path $installRoot '.tmp/local356/workbench-before-lora.exe'
if ((Get-Item -LiteralPath $built).VersionInfo.ProductVersion -ne '0.4.197') {throw '构建版本不符'}
if (Get-Process -Name MiniMax-H3-Workbench -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $target}) {throw '正在运行的工作台需先退出'}
Copy-Item -LiteralPath $built -Destination $stage
[System.IO.File]::Replace($stage,$target,$backup)
if ((Get-FileHash -LiteralPath $target).Hash -ne (Get-FileHash -LiteralPath $built).Hash) {throw '安装文件校验失败'}
$desktop=Start-Process -FilePath $target -WorkingDirectory $installRoot -ArgumentList '--start-local-service' -PassThru
Write-Output "desktop_pid=$($desktop.Id) installed_sha256=$((Get-FileHash -LiteralPath $target).Hash)"
