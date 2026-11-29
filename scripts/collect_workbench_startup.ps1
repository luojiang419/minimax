param(
    [string]$InstallRoot = '',
    [string]$OutputDirectory = '',
    [switch]$SkipLaunch
)

$ErrorActionPreference = 'Stop'
if (-not $InstallRoot) { $InstallRoot = Split-Path -Parent $PSScriptRoot }
$InstallRoot = [IO.Path]::GetFullPath($InstallRoot.Trim('"'))
$executable = Join-Path $InstallRoot 'MiniMax-H3-Workbench.exe'
if (-not (Test-Path -LiteralPath $executable -PathType Leaf)) {
    $InstallRoot = [IO.Path]::GetFullPath((Read-Host '请输入工作台安装目录').Trim('"'))
    $executable = Join-Path $InstallRoot 'MiniMax-H3-Workbench.exe'
}
if (-not $OutputDirectory) {
    $OutputDirectory = Join-Path ([Environment]::GetFolderPath('Desktop')) ('MiniMaxH3-启动诊断-' + (Get-Date -Format 'yyyyMMdd-HHmmss'))
}
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
$report = Join-Path $OutputDirectory '启动报告.txt'
$started = Get-Date
@("MiniMax H3 原生启动诊断", "时间：$($started.ToString('o'))", "安装目录：$InstallRoot", '不修改配置，不关闭任何已有进程，不采集 API 密钥、提示词或作品。') |
    Set-Content -LiteralPath $report -Encoding UTF8

function Record-Section([string]$Title, [scriptblock]$Read) {
    "`r`n===== $Title =====" | Add-Content -LiteralPath $report -Encoding UTF8
    try { (& $Read | Out-String -Width 4096).TrimEnd() | Add-Content -LiteralPath $report -Encoding UTF8 }
    catch { "采集失败：$($_.Exception.Message)" | Add-Content -LiteralPath $report -Encoding UTF8 }
}

Record-Section 'Windows 版本' {
    $windows = Get-ItemProperty 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion'
    [pscustomobject]@{ ProductName=$windows.ProductName; DisplayVersion=$windows.DisplayVersion; ReleaseId=$windows.ReleaseId;
        Build=$windows.CurrentBuild; UBR=$windows.UBR; OSArchitecture=(Get-CimInstance Win32_OperatingSystem).OSArchitecture;
        PowerShell=$PSVersionTable.PSVersion.ToString() } | Format-List
}
Record-Section '实际 EXE' {
    $file = Get-Item -LiteralPath $executable
    $hash = (Get-FileHash -LiteralPath $executable -Algorithm SHA256).Hash.ToLowerInvariant()
    [pscustomobject]@{ Path=$file.FullName; Size=$file.Length; Version=$file.VersionInfo.ProductVersion; SHA256=$hash;
        MatchesWebViewPatch=($hash -eq 'c256ac35eb7938cae26ba5128710e9cd4ea343bf4233ab9375ceb692bea4d6f6');
        MatchesStatusPatch=($hash -eq '2799cdd78c881c1375d75c398dca0ecfd7dd53189c50e32e590ac934d76b558b') } | Format-List
}
Record-Section '启动前已有工作台进程（包括其他安装目录）' {
    Get-CimInstance Win32_Process -Filter "Name='MiniMax-H3-Workbench.exe'" |
        Select-Object ProcessId,ParentProcessId,ExecutablePath,CreationDate | Format-List
}
Record-Section 'WebView2 运行时' {
    $clients = @('HKLM:\SOFTWARE\WOW6432Node\Microsoft\EdgeUpdate\Clients', 'HKLM:\SOFTWARE\Microsoft\EdgeUpdate\Clients',
                 'HKCU:\SOFTWARE\Microsoft\EdgeUpdate\Clients')
    foreach ($client in $clients) {
        if (Test-Path $client) {
            Get-ChildItem $client | ForEach-Object { Get-ItemProperty $_.PSPath } |
                Where-Object { $_.name -match 'WebView' } | Select-Object name,pv,location,PSPath | Format-List
        }
    }
}
Record-Section '版本与缓存标记' {
    foreach ($relative in @('config/service-upgrade-version.txt','config/workbench-web-cache-version.txt')) {
        $marker = Join-Path $InstallRoot $relative
        if (Test-Path -LiteralPath $marker) { "$relative = $([IO.File]::ReadAllText($marker).Trim())" }
        else { "$relative = 未生成" }
    }
}

if (-not $SkipLaunch) {
    Write-Host '正在启动目标工作台并观察 12 秒，请不要手动关闭新窗口。'
    Record-Section '本次启动结果' {
        $env:RUST_BACKTRACE = '1'
        $process = Start-Process -FilePath $executable -WorkingDirectory $InstallRoot -WindowStyle Normal -PassThru `
            -RedirectStandardOutput (Join-Path $OutputDirectory '启动标准输出.txt') `
            -RedirectStandardError (Join-Path $OutputDirectory '启动错误输出.txt')
        # WinPS 5.1 的 PassThru 对象需先持有进程句柄，才能在快速退出后读取真实退出码。
        $nativeHandle = $process.Handle
        "启动 PID：$($process.Id)"
        if ($process.WaitForExit(12000)) {
            $process.Refresh()
            "进程已退出，退出码：$($process.ExitCode)"
            "退出码十六进制：0x$(([BitConverter]::ToUInt32([BitConverter]::GetBytes([int]$process.ExitCode),0)).ToString('X8'))"
        } else {
            $process.Refresh()
            "进程仍在运行，窗口句柄：$($process.MainWindowHandle)，窗口标题：$($process.MainWindowTitle)"
            '诊断工具保留该进程运行，请检查窗口或托盘状态。'
        }
    }
}
Record-Section '启动后工作台进程' {
    Get-CimInstance Win32_Process -Filter "Name='MiniMax-H3-Workbench.exe'" |
        Select-Object ProcessId,ParentProcessId,ExecutablePath,CreationDate | Format-List
}
Record-Section '相关 Windows 应用故障事件（最近 20 分钟）' {
    $events = Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000,1001,1026; StartTime=$started.AddMinutes(-20)} -ErrorAction SilentlyContinue |
        Where-Object { $_.Message -match 'MiniMax-H3-Workbench|msedgewebview2|WebView2Loader' }
    if ($events) { $events | Select-Object TimeCreated,Id,ProviderName,Message | Format-List }
    else { '没有匹配的故障事件。' }
}
Record-Section '最近桌面生命周期记录' {
    $eventsFile = Join-Path $InstallRoot 'logs/desktop-service-events.jsonl'
    if (Test-Path -LiteralPath $eventsFile) { Get-Content -LiteralPath $eventsFile -Encoding UTF8 -Tail 40 }
    else { '未生成 desktop-service-events.jsonl（可能尚未完成原生初始化）。' }
}
Record-Section '升级恢复错误' {
    $errorFile = Join-Path $InstallRoot 'outputs/runtime/service-upgrade/last-error.txt'
    if (Test-Path -LiteralPath $errorFile) { Get-Content -LiteralPath $errorFile -Encoding UTF8 -Tail 20 }
    else { '没有升级恢复错误文件。' }
}
$archive = $OutputDirectory + '.zip'
Compress-Archive -Path (Join-Path $OutputDirectory '*') -DestinationPath $archive -Force
Write-Host "`n诊断完成，请把这个 ZIP 发回：`n$archive"
Write-Host "完整报告：$report"
