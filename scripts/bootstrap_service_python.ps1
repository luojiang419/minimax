param(
    [Parameter(Mandatory=$true)][string]$InstallRoot,
    [string]$ManifestPath = '',
    [switch]$PrepareOnly,
    [switch]$VerifyOnly
)
$ErrorActionPreference = 'Stop'
$rootPath = [IO.Path]::GetFullPath($InstallRoot).TrimEnd('\','/')
if (-not $ManifestPath) { $ManifestPath = Join-Path $rootPath 'scripts/service-python.json' }
$manifest = Get-Content -LiteralPath $ManifestPath -Raw -Encoding UTF8 | ConvertFrom-Json
if ($manifest.schema -ne 1 -or $manifest.feature -ne 'service-python' -or $manifest.platform -ne 'win_amd64' -or
    $manifest.version -notmatch '^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$') { throw '服务Python清单无效' }
$prefix = "https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/h3-deps/$($manifest.version)/"
if ($manifest.archive.urls.Count -ne 1 -or $manifest.archive.urls[0] -ne ($prefix + 'service-python.zip') -or
    $manifest.archive.sha256 -notmatch '^[a-f0-9]{64}$' -or $manifest.archive.size -le 0) { throw '服务Python资源未固定到魔塔版本' }
if ($rootPath -eq [IO.Path]::GetPathRoot($rootPath).TrimEnd('\') -or
    (-not (Test-Path -LiteralPath (Join-Path $rootPath 'app/server.py')) -and
     -not (Test-Path -LiteralPath (Join-Path $rootPath 'MiniMax-H3-Workbench.exe')))) { throw '请选择已有工作台安装目录' }
for ($ancestor = [IO.DirectoryInfo]$rootPath; $null -ne $ancestor; $ancestor = $ancestor.Parent) {
    if (Test-Path -LiteralPath (Join-Path $ancestor.FullName '.git')) { throw '不能覆盖开发源码仓库' }
    if ($ancestor.Exists -and ($ancestor.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '安装路径不能包含目录连接' }
}
function Safe-Path([string]$Base, [string]$Relative) {
    if ([IO.Path]::IsPathRooted($Relative) -or $Relative.Contains(':') -or ($Relative.Replace('\','/').Split('/') -contains '..')) { throw '服务Python清单包含非法路径' }
    $value = [IO.Path]::GetFullPath((Join-Path $Base $Relative))
    if (-not $value.StartsWith(($Base.TrimEnd('\') + '\'), [StringComparison]::OrdinalIgnoreCase)) { throw '服务Python路径越界' }
    for ($node = [IO.FileInfo]$value; $null -ne $node; ) {
        if ($node.Exists -and ($node.Attributes -band [IO.FileAttributes]::ReparsePoint)) { throw '服务Python路径包含重解析点' }
        if ($node.FullName -eq $Base) { break }
        if ($node -is [IO.DirectoryInfo]) { $node=$node.Parent } else { $node=$node.Directory }
    }
    return $value
}
function Matches([string]$File, $Spec) {
    return (Test-Path -LiteralPath $File -PathType Leaf) -and
        (Get-Item -LiteralPath $File).Length -eq $Spec.size -and
        (Get-FileHash -LiteralPath $File -Algorithm SHA256).Hash.ToLowerInvariant() -eq $Spec.sha256
}
function Probe([string]$Python) {
    if (-not (Test-Path -LiteralPath $Python)) { return $false }
    $info = New-Object Diagnostics.ProcessStartInfo
    $info.FileName=$Python
    $info.Arguments='-X utf8 -c "import sys,ssl,sqlite3,fastapi,uvicorn,psutil,numpy,PIL,requests,aiohttp,websockets; assert sys.version_info[:2]==(3,12); print(''SERVICE_PYTHON_OK'')"'
    $info.UseShellExecute=$false; $info.CreateNoWindow=$true
    $info.RedirectStandardOutput=$true; $info.RedirectStandardError=$true
    $info.EnvironmentVariables.Remove('PYTHONHOME'); $info.EnvironmentVariables.Remove('PYTHONPATH')
    $process=New-Object Diagnostics.Process; $process.StartInfo=$info
    try {
        $null=$process.Start(); $out=$process.StandardOutput.ReadToEndAsync(); $err=$process.StandardError.ReadToEndAsync()
        if (-not $process.WaitForExit(30000)) { $process.Kill(); return $false }
        return $process.ExitCode -eq 0 -and $out.Result.Contains('SERVICE_PYTHON_OK')
    } catch { return $false } finally { $process.Dispose() }
}
$target = Safe-Path $rootPath 'runtime/service-python'
$python = Join-Path $target 'python.exe'
$healthy = $true
foreach ($file in $manifest.critical_files.PSObject.Properties) {
    if (-not (Matches (Safe-Path $target $file.Name) $file.Value)) { $healthy=$false; break }
}
if ($healthy) { $healthy = Probe $python }
if ($VerifyOnly) { if ($healthy) { exit 0 } else { exit 1 } }
$logDir=Safe-Path $rootPath 'logs'; New-Item -ItemType Directory -Force -Path $logDir | Out-Null
$mutexHasher=[Security.Cryptography.SHA256]::Create()
$mutexId=([BitConverter]::ToString($mutexHasher.ComputeHash([Text.Encoding]::UTF8.GetBytes($rootPath.ToLowerInvariant())))).Replace('-','')
$mutexHasher.Dispose(); $mutex=New-Object Threading.Mutex($false, ('Local\MiniMaxServicePython-'+$mutexId))
$locked=$false
try {
    $locked=$mutex.WaitOne(1800000)
    if (-not $locked) { throw '等待服务Python修复锁超时' }
    if (-not $healthy) {
        Write-Host '正在自动修复独立服务Python，不需要系统Python或旧Python…'
        $cache=Safe-Path $rootPath ('outputs/runtime/service-python-downloads/'+$manifest.version)
        New-Item -ItemType Directory -Force -Path $cache | Out-Null
        $archive=Join-Path $cache 'service-python.zip'; $part=$archive+'.part'
        if (-not (Matches $archive $manifest.archive)) {
            [Net.ServicePointManager]::SecurityProtocol=[Net.SecurityProtocolType]::Tls12
            for ($attempt=0; $attempt -lt 3; $attempt++) {
                $response=$null; $stream=$null; $fileStream=$null
                try {
                    $offset=0L
                    if (Test-Path -LiteralPath $part) { $offset=(Get-Item -LiteralPath $part).Length }
                    if ($offset -ge $manifest.archive.size) { $offset=0L }
                    $request=[Net.HttpWebRequest]::Create($manifest.archive.urls[0]); $request.Timeout=60000; $request.ReadWriteTimeout=60000
                    $request.UserAgent='MiniMax-ServicePython-Bootstrap/1.0'
                    if ($offset -gt 0) { $request.AddRange($offset) }
                    $response=$request.GetResponse()
                    if ($offset -gt 0 -and [int]$response.StatusCode -eq 206) {
                        if (-not $response.Headers['Content-Range'].StartsWith("bytes $offset-")) { throw '服务Python续传范围无效' }
                    } else { $offset=0L }
                    $mode=if ($offset -gt 0) { [IO.FileMode]::Append } else { [IO.FileMode]::Create }
                    $stream=$response.GetResponseStream(); $fileStream=[IO.File]::Open($part,$mode,[IO.FileAccess]::Write,[IO.FileShare]::None)
                    $buffer=New-Object byte[] (1024*1024)
                    while (($count=$stream.Read($buffer,0,$buffer.Length)) -gt 0) { $fileStream.Write($buffer,0,$count) }
                    $fileStream.Dispose();$fileStream=$null
                    if (-not (Matches $part $manifest.archive)) { throw '服务Python下载大小或SHA256不一致' }
                    Move-Item -LiteralPath $part -Destination $archive -Force
                    break
                } catch {
                    if ($attempt -eq 2) { throw }
                } finally {
                    if ($fileStream) { $fileStream.Dispose() }; if ($stream) { $stream.Dispose() }; if ($response) { $response.Dispose() }
                }
            }
        }
        Add-Type -AssemblyName System.IO.Compression.FileSystem
        $stage=Safe-Path $rootPath ('runtime/service-python.preparing-'+[Guid]::NewGuid().ToString('N'))
        New-Item -ItemType Directory -Path $stage | Out-Null
        $zip=[IO.Compression.ZipFile]::OpenRead($archive)
        try {
            foreach ($entry in $zip.Entries) {
                $dest=Safe-Path $stage $entry.FullName
                if ($entry.FullName.EndsWith('/')) { New-Item -ItemType Directory -Force -Path $dest | Out-Null; continue }
                New-Item -ItemType Directory -Force -Path ([IO.Path]::GetDirectoryName($dest)) | Out-Null
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$dest,$true)
            }
        } finally { $zip.Dispose() }
        foreach ($file in $manifest.files.PSObject.Properties) {
            if (-not (Matches (Safe-Path $stage $file.Name) $file.Value)) { throw ('服务Python解包文件校验失败：'+$file.Name) }
        }
        if (-not (Probe (Join-Path $stage 'python.exe'))) { throw '新的独立Python无法运行或关键模块导入失败，旧环境未覆盖' }
        if (Test-Path -LiteralPath $target) {
            $running=@(Get-CimInstance Win32_Process | Where-Object { $_.ExecutablePath -and $_.ExecutablePath.StartsWith(($target+'\'),[StringComparison]::OrdinalIgnoreCase) })
            if ($running.Count -gt 0) { throw '独立服务Python仍被进程占用，请停止工作台服务后重试' }
            Move-Item -LiteralPath $target -Destination ($target+'.previous-'+[Guid]::NewGuid().ToString('N'))
        }
        Move-Item -LiteralPath $stage -Destination $target
    }
    Write-Host '独立服务Python与关键API依赖已验证可运行。'
} catch {
    [IO.File]::WriteAllText((Join-Path $logDir 'service-python-bootstrap-error.txt'), $_.Exception.ToString(), [Text.UTF8Encoding]::new($false))
    throw
} finally { if ($locked) { $mutex.ReleaseMutex() }; $mutex.Dispose() }
if (-not $PrepareOnly) {
    Remove-Item Env:\PYTHONHOME,Env:\PYTHONPATH -ErrorAction SilentlyContinue
    & $python -X utf8 (Join-Path $rootPath 'scripts/repair_arm64.py') --root $rootPath --auto
    if ($LASTEXITCODE -ne 0) { throw ('ARM运行环境准备失败，独立服务Python正常；退出码：'+$LASTEXITCODE+'。详见logs/arm64-auto-last-error.json') }
}
