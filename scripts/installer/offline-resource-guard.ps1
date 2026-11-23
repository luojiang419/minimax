param(
    [ValidateSet('Detect', 'Prepare', 'Machine')][string]$Action = 'Detect',
    [string]$Root,
    [string]$Adjacent,
    [string]$ResultFile,
    [string]$Manifest,
    [switch]$AllowFresh,
    [int]$GraceSeconds = 5
)
$ErrorActionPreference = 'Stop'
$LogReady = $false

function Test-WorkbenchRoot([string]$Path) {
    if (-not $Path) { return $false }
    return ((Test-Path -LiteralPath (Join-Path $Path 'MiniMax-H3-Workbench.exe') -PathType Leaf) -and
        (Test-Path -LiteralPath (Join-Path $Path 'app\server.py') -PathType Leaf) -and
        -not (Test-Path -LiteralPath (Join-Path $Path '.git')))
}

function Get-DetectedRoots {
    $candidates = [System.Collections.Generic.List[string]]::new()
    foreach ($proc in @(Get-CimInstance Win32_Process -Filter "Name = 'MiniMax-H3-Workbench.exe'")) {
        if ($proc.ExecutablePath) { $candidates.Add((Split-Path -Parent $proc.ExecutablePath)) }
    }
    if ($Adjacent) {
        $directory = [IO.Path]::GetFullPath($Adjacent)
        while ($directory -and $directory -ne [IO.Path]::GetPathRoot($directory)) {
            $candidates.Add($directory)
            $directory = Split-Path -Parent $directory
        }
    }
    foreach ($hive in @([Microsoft.Win32.RegistryHive]::CurrentUser, [Microsoft.Win32.RegistryHive]::LocalMachine)) {
        foreach ($view in @([Microsoft.Win32.RegistryView]::Registry64, [Microsoft.Win32.RegistryView]::Registry32)) {
            $registry = [Microsoft.Win32.RegistryKey]::OpenBaseKey($hive, $view)
            try {
                foreach ($keyName in @('Software\MiniMaxH3\Launcher',
                    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{64B94350-4AC3-4E03-B024-544AACBEEA31}_is1',
                    'Software\Microsoft\Windows\CurrentVersion\Uninstall\{A6522A82-D14F-4844-B805-E61F8C423E69}_is1')) {
                    $key = $registry.OpenSubKey($keyName)
                    if ($key) {
                        try { $value = $key.GetValue('InstallLocation'); if ($value) { $candidates.Add($value) } }
                        finally { $key.Dispose() }
                    }
                }
            } finally { $registry.Dispose() }
        }
    }
    $shell = New-Object -ComObject WScript.Shell
    foreach ($folder in @([Environment]::GetFolderPath('Desktop'), [Environment]::GetFolderPath('CommonDesktopDirectory'))) {
        if (-not $folder) { continue }
        foreach ($link in @(Get-ChildItem -LiteralPath $folder -Filter '*MiniMax*.lnk' -ErrorAction SilentlyContinue)) {
            $target = $shell.CreateShortcut($link.FullName).TargetPath
            if ($target) { $candidates.Add((Split-Path -Parent $target)) }
        }
    }
    $candidates.Add((Join-Path $env:LOCALAPPDATA 'MiniMax H3'))
    $candidates.Add((Join-Path $env:ProgramFiles 'MiniMax H3'))
    @($candidates | Select-Object -Unique | Where-Object { Test-WorkbenchRoot $_ })
}

function Assert-NoReparse([string]$Path, $Checked) {
    $current = $Path
    while ($current -and $Checked.Add($current)) {
        if (Test-Path -LiteralPath $current) {
            $item = Get-Item -LiteralPath $current -Force
            if ($item.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw "安装路径经过目录连接或符号链接：$current" }
        }
        $parent = Split-Path -Parent $current
        if ($parent -eq $current) { break }
        $current = $parent
    }
}

function Test-OwnedProcess($Process, [string]$InstallRoot) {
    $prefix = $InstallRoot.TrimEnd('\') + '\'
    $names = @('MiniMax-H3-Workbench.exe', 'python.exe', 'pythonw.exe', 'llama-server.exe', 'ffmpeg.exe', 'ffprobe.exe', 'video-depth-worker.exe')
    if ($Process.ExecutablePath -and $Process.ExecutablePath.StartsWith($prefix, [StringComparison]::OrdinalIgnoreCase) -and $names -contains $Process.Name) {
        return $true
    }
    # External interpreters count only when a known service script uses an absolute path in this installation.
    if ($Process.Name -notin @('python.exe', 'pythonw.exe', 'powershell.exe', 'pwsh.exe') -or -not $Process.CommandLine) { return $false }
    $escaped = [regex]::Escape($prefix)
    return $Process.CommandLine -match ('(?i)(?:^|[\s"''])(?:' + $escaped + ')(?:app[\\/]server\.py|vendor[\\/]ComfyUI[\\/]main\.py|scripts[\\/](?:start_web|start_compute_node)\.ps1|tools[\\/]clone_depth[\\/]worker[\\/]main\.py)(?:[\s"'']|$)')
}

function Stop-TargetWorkbench([string]$InstallRoot) {
    $excluded = [System.Collections.Generic.HashSet[int]]::new()
    $currentId = $PID
    $snapshot = @(Get-CimInstance Win32_Process)
    while ($currentId -and $excluded.Add([int]$currentId)) {
        $parent = $snapshot | Where-Object ProcessId -eq $currentId | Select-Object -First 1
        if (-not $parent) { break }
        $currentId = [int]$parent.ParentProcessId
    }
    $running = @($snapshot | Where-Object { -not $excluded.Contains([int]$_.ProcessId) -and (Test-OwnedProcess $_ $InstallRoot) })
    foreach ($proc in $running) {
        $native = Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue
        if ($native) { $null = $native.CloseMainWindow() }
    }
    if ($running.Count) { Start-Sleep -Seconds ([Math]::Max(0, $GraceSeconds)) }
    for ($attempt = 0; $attempt -lt 3; $attempt++) {
        $snapshot = @(Get-CimInstance Win32_Process)
        $owned = @($snapshot | Where-Object { -not $excluded.Contains([int]$_.ProcessId) -and (Test-OwnedProcess $_ $InstallRoot) })
        if (-not $owned.Count) { return }
        # Capture descendants before stopping their parents; do not use process-name-wide taskkill.
        $ids = [System.Collections.Generic.HashSet[int]]::new()
        foreach ($proc in $owned) { $null = $ids.Add([int]$proc.ProcessId) }
        do {
            $added = $false
            foreach ($proc in $snapshot) {
                if ($ids.Contains([int]$proc.ParentProcessId) -and -not $excluded.Contains([int]$proc.ProcessId)) {
                    if ($ids.Add([int]$proc.ProcessId)) { $added = $true }
                }
            }
        } while ($added)
        foreach ($proc in $snapshot | Where-Object { $ids.Contains([int]$_.ProcessId) }) {
            # Revalidate PID creation time so PID reuse cannot target a different process.
            $live = Get-CimInstance Win32_Process -Filter "ProcessId = $($proc.ProcessId)"
            if ($live -and $live.CreationDate -eq $proc.CreationDate) {
                Write-Output "关闭 $($proc.Name) PID $($proc.ProcessId)"
                try { Stop-Process -Id $proc.ProcessId -Force -ErrorAction Stop }
                catch {
                    # A graceful exit can race with the final force-close.
                    if (Get-Process -Id $proc.ProcessId -ErrorAction SilentlyContinue) { throw }
                }
            }
        }
        Start-Sleep -Milliseconds 400
    }
    throw '工作台或后端仍在运行，已停止安装，防止覆盖占用文件。'
}

try {
    if ($Action -eq 'Machine') {
        $system = Get-CimInstance Win32_ComputerSystem
        $processor = Get-CimInstance Win32_Processor | Select-Object -First 1
        $operatingSystem = Get-CimInstance Win32_OperatingSystem
        $gpus = @()
        $smi = Get-Command nvidia-smi.exe -ErrorAction SilentlyContinue
        if ($smi) {
            $rows = @(& $smi.Source --query-gpu=name,memory.total,compute_cap,driver_version --format=csv,noheader,nounits 2>$null)
            if ($LASTEXITCODE -eq 0) {
                foreach ($row in $rows) {
                    $columns = $row -split ','
                    if ($columns.Count -ge 4) { $gpus += [pscustomobject]@{ name=$columns[0].Trim(); vram_mib=$columns[1].Trim(); compute_cap=$columns[2].Trim(); driver=$columns[3].Trim() } }
                }
            }
        }
        if (-not $gpus.Count) {
            $gpus = @(Get-CimInstance Win32_VideoController | ForEach-Object { [pscustomobject]@{ name=$_.Name; vram_mib='unknown'; compute_cap='unknown'; driver=$_.DriverVersion } })
        }
        $gpuText = ($gpus | ForEach-Object { "$($_.name) / $($_.vram_mib) MiB / SM $($_.compute_cap)" }) -join '; '
        $memoryGiB = [Math]::Round($system.TotalPhysicalMemory / 1GB, 1)
        $data = @{ cpu=$processor.Name; memory_gib=$memoryGiB; os=$operatingSystem.Caption; gpus=@($gpus); summary="GPU: $gpuText; RAM: $memoryGiB GiB; CPU: $($processor.Name)" }
        [IO.File]::WriteAllText($ResultFile, ($data | ConvertTo-Json -Depth 6), [Text.UTF8Encoding]::new($false))
        exit 0
    }
    if ($Action -eq 'Detect') {
        $roots = @(Get-DetectedRoots)
        if ($ResultFile) {
            $value = if ($roots.Count) { $roots[0] } else { '' }
            [IO.File]::WriteAllText($ResultFile, $value, [Text.UTF8Encoding]::new($false))
        } else { $roots }
        exit 0
    }
    if ((Test-Path -LiteralPath (Join-Path $Root '.git')) -or (-not (Test-WorkbenchRoot $Root) -and -not $AllowFresh)) { throw '目录不是已安装工作台，或是开发源码仓库。' }
    $Root = [IO.Path]::GetFullPath($Root).TrimEnd('\')
    if ($Root -eq [IO.Path]::GetPathRoot($Root).TrimEnd('\')) { throw '不能安装到磁盘根目录。' }
    $plan = Get-Content -LiteralPath $Manifest -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($plan.schema -ne 1) { throw '不支持的离线安装清单。' }
    $exe = Join-Path $Root 'MiniMax-H3-Workbench.exe'
    $version = if (Test-Path -LiteralPath $exe) { [Diagnostics.FileVersionInfo]::GetVersionInfo($exe).FileVersion } else { '' }
    if ($version -match '^(\d+\.\d+\.\d+)') {
        if ([version]$Matches[1] -gt [version]$plan.application_version) { throw '工作台版本高于资源包，请使用配套新版离线包，避免依赖降级。' }
    }
    $checked = [System.Collections.Generic.HashSet[string]]::new([StringComparer]::OrdinalIgnoreCase)
    Assert-NoReparse $Root $checked
    foreach ($relative in @('logs', 'logs\offline-resources-guard.log', 'outputs\offline-resources\ready.json')) {
        Assert-NoReparse (Join-Path $Root $relative) $checked
    }
    [long]$required = 536870912
    foreach ($file in $plan.files) {
        $relative = [string]$file.path
        if ($relative -match '(^[\\/]|:|(^|[\\/])\.\.([\\/]|$))') { throw "清单包含非法路径：$relative" }
        $destination = [IO.Path]::GetFullPath((Join-Path $Root $relative))
        if (-not $destination.StartsWith($Root + '\', [StringComparison]::OrdinalIgnoreCase)) { throw '目标超出工作台目录。' }
        Assert-NoReparse $destination $checked
        $existing = Get-Item -LiteralPath $destination -ErrorAction SilentlyContinue
        if (-not $file.skip -and (-not $file.model -or -not $existing -or $existing.Length -ne $file.size)) { $required += [long]$file.size }
    }
    $drive = [IO.DriveInfo]::new([IO.Path]::GetPathRoot($Root))
    if ($drive.DriveFormat -eq 'FAT32' -and @($plan.files | Where-Object { $_.size -ge 4294967296 }).Count) {
        throw '安装盘为 FAT32，无法保存大型模型。请将工作台移至 NTFS 或 exFAT 磁盘。'
    }
    if ($drive.AvailableFreeSpace -lt $required) { throw ('磁盘空间不足，需要至少 {0:N1} GiB 剩余空间。' -f ($required / 1GB)) }
    New-Item -ItemType Directory -Path (Join-Path $Root 'logs') -Force | Out-Null
    $LogReady = $true
    Start-Transcript -Path (Join-Path $Root 'logs\offline-resources-guard.log') -Append | Out-Null
    Stop-TargetWorkbench $Root
    # A previous success receipt must not survive an interrupted repair.
    $receipt = Join-Path $Root 'outputs\offline-resources\ready.json'
    if (Test-Path -LiteralPath $receipt) { Remove-Item -LiteralPath $receipt -Force }
    Stop-Transcript | Out-Null
    exit 0
} catch {
    Write-Error -ErrorAction Continue $_
    if ($LogReady) {
        $logDirectory = Join-Path $Root 'logs'
        if (Test-Path -LiteralPath $logDirectory) {
            Add-Content -LiteralPath (Join-Path $logDirectory 'offline-resources-guard.log') -Value $_ -Encoding UTF8
        }
    }
    exit 2
}
