param(
    [string]$ProcessName = 'MiniMax-H3-Workbench',
    [int]$GraceSeconds = 5
)

$ErrorActionPreference = 'Stop'

function Get-WorkbenchProcesses {
    @(Get-Process -Name $ProcessName -ErrorAction SilentlyContinue)
}

$running = Get-WorkbenchProcesses
foreach ($process in $running) {
    try { $null = $process.CloseMainWindow() } catch { }
}

$deadline = [DateTime]::UtcNow.AddSeconds([Math]::Max(0, $GraceSeconds))
while ((Get-WorkbenchProcesses).Count -gt 0 -and [DateTime]::UtcNow -lt $deadline) {
    Start-Sleep -Milliseconds 250
}

foreach ($process in (Get-WorkbenchProcesses)) {
    try {
        Stop-Process -Id $process.Id -Force -ErrorAction Stop
    } catch {
        Write-Error "Failed to stop old workbench process PID $($process.Id): $_"
        exit 2
    }
}

Start-Sleep -Milliseconds 300
if ((Get-WorkbenchProcesses).Count -gt 0) {
    Write-Error 'Old workbench process is still running.'
    exit 3
}
exit 0
