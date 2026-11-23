$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$pidFile = Join-Path $root '.tmp/cloud-local-demo/service.pid'
if (-not (Test-Path -LiteralPath $pidFile)) {
    Write-Output 'Local cloud demo is not running.'
    exit 0
}
$servicePid = [int](Get-Content -LiteralPath $pidFile -Raw).Trim()
$process = Get-CimInstance Win32_Process -Filter "ProcessId=$servicePid"
if (-not $process) {
    Write-Output 'Local cloud demo process already exited.'
    exit 0
}
if ($process.CommandLine -notmatch 'scripts[/\\]cloud_local_demo\.py') {
    throw "PID $servicePid is not the local cloud demo; stop refused."
}
Stop-Process -Id $servicePid
Write-Output 'Local cloud demo stopped.'
