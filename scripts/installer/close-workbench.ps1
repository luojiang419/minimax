param(
    [Parameter(Mandatory = $true)][string]$InstallRoot,
    [Parameter(Mandatory = $true)][string]$ServiceInspector,
    [int]$GraceSeconds = 5
)

$ErrorActionPreference = 'Stop'
$targetRoot = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\', '/')
$targetExe = Join-Path $targetRoot 'MiniMax-H3-Workbench.exe'

function Get-WorkbenchProcesses {
    # 不能按名称关闭其他安装目录或节点客户端。
    @(Get-CimInstance Win32_Process -Filter "Name = 'MiniMax-H3-Workbench.exe'" | Where-Object {
        $_.ExecutablePath -and [string]::Equals(
            [IO.Path]::GetFullPath($_.ExecutablePath), $targetExe, [StringComparison]::OrdinalIgnoreCase)
    })
}

try {
    foreach ($process in (Get-WorkbenchProcesses)) {
        try { $null = (Get-Process -Id $process.ProcessId -ErrorAction Stop).CloseMainWindow() } catch { }
    }
    $deadline = [DateTime]::UtcNow.AddSeconds([Math]::Max(0, $GraceSeconds))
    while ((Get-WorkbenchProcesses).Count -gt 0 -and [DateTime]::UtcNow -lt $deadline) {
        Start-Sleep -Milliseconds 250
    }
    foreach ($process in (Get-WorkbenchProcesses)) {
        Stop-Process -Id $process.ProcessId -Force -ErrorAction Stop
    }
    if ((Get-WorkbenchProcesses).Count -gt 0) { throw '旧工作台仍在运行，升级已停止。' }

    # 从本次安装器提取新核验工具，不依赖任意旧版本是否已带该功能。
    $servicePython = @('runtime/service-python/python.exe', 'runtime/python/python.exe', '.venv/Scripts/python.exe') |
        ForEach-Object { Join-Path $targetRoot $_ } |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } | Select-Object -First 1
    $existingInstall = (Test-Path -LiteralPath $targetExe) -or
        (Test-Path -LiteralPath (Join-Path $targetRoot 'app/server.py'))
    if (-not $servicePython -and $existingInstall) {
        # 极早的部署可能使用系统Python；仅借它执行新归属核验，不按命令猜测并强杀。
        $servicePython = Get-CimInstance Win32_Process | Where-Object {
            $_.Name -match '^python(w)?([0-9.]+)?\.exe$' -and $_.ExecutablePath -and
            $_.CommandLine -match '(?i)(-m\s+app\.server|ComfyUI[\\/]main\.py)'
        } | Select-Object -ExpandProperty ExecutablePath -Unique | Select-Object -First 1
    }
    if ($servicePython) {
        $report = & $servicePython -I $ServiceInspector --stop-for-upgrade $targetRoot
        if ($LASTEXITCODE -ne 0) { throw '旧后台退出或归属核验失败，升级已停止。' }
        $logDirectory = Join-Path $targetRoot 'logs'
        New-Item -ItemType Directory -Force -Path $logDirectory | Out-Null
        [IO.File]::WriteAllText((Join-Path $logDirectory 'upgrade-services.json'), ($report -join "`n"))
    }
    exit 0
} catch {
    Write-Error $_
    exit 2
}
