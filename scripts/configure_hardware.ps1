param([string]$Root = (Split-Path -Parent $PSScriptRoot), [switch]$DetectOnly)
$ErrorActionPreference = 'Stop'

function Get-H3HostArchitecture {
    param([string[]]$Signals = @(), [string]$RegistryArchitecture = '')
    if (-not $Signals.Count) {
        $Signals = @($env:PROCESSOR_ARCHITEW6432, $env:PROCESSOR_ARCHITECTURE)
        try { $Signals += [System.Runtime.InteropServices.RuntimeInformation]::OSArchitecture.ToString() } catch {}
        try {
            $RegistryArchitecture = (Get-ItemProperty -LiteralPath 'Registry::HKEY_LOCAL_MACHINE\SYSTEM\CurrentControlSet\Control\Session Manager\Environment' -Name PROCESSOR_ARCHITECTURE).PROCESSOR_ARCHITECTURE
        } catch {}
    }
    if (@($Signals + $RegistryArchitecture | Where-Object { $_ -match '^(ARM64|aarch64)$' }).Count) { return 'arm64' }
    if (@($Signals + $RegistryArchitecture | Where-Object { $_ -match '^(AMD64|x86_64|x64)$' }).Count) { return 'amd64' }
    return 'unknown'
}

function Get-H3PEArchitecture {
    param([string]$Path)
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return 'missing' }
    $stream = [IO.File]::OpenRead($Path)
    try {
        $reader = New-Object IO.BinaryReader($stream)
        if ($stream.Length -lt 64 -or $reader.ReadUInt16() -ne 0x5A4D) { return 'unknown' }
        $stream.Position = 0x3C
        $offset = $reader.ReadInt32()
        if ($offset -lt 0 -or $offset + 6 -gt $stream.Length) { return 'unknown' }
        $stream.Position = $offset
        if ($reader.ReadUInt32() -ne 0x4550) { return 'unknown' }
        switch ($reader.ReadUInt16()) { 0x8664 { return 'amd64' }; 0xAA64 { return 'arm64' }; 0x014C { return 'x86' }; default { return 'unknown' } }
    } finally { $stream.Dispose() }
}

function Get-H3InstallProfile {
    param([string]$InstallRoot, [string]$HostArchitecture = (Get-H3HostArchitecture))
    $python = Join-Path $InstallRoot 'runtime\python\python.exe'
    if (-not (Test-Path -LiteralPath $python -PathType Leaf)) { $python = Join-Path $InstallRoot '.venv\Scripts\python.exe' }
    $pythonArchitecture = Get-H3PEArchitecture $python
    $strategy = 'standard'
    if ($HostArchitecture -eq 'arm64') {
        $strategy = switch ($pythonArchitecture) {
            'amd64' { 'windows-arm64-x64-compat' }
            'arm64' { 'windows-arm64-native' }
            default { 'windows-arm64-runtime-unavailable' }
        }
    }
    return [ordered]@{
        schema = 1; host_architecture = $HostArchitecture; python_architecture = $pythonArchitecture
        strategy = $strategy; compatibility_version = $(if ($strategy -eq 'windows-arm64-x64-compat') { '1.0.0' } else { $null })
        detected_at = [DateTimeOffset]::Now.ToString('o')
    }
}

function Set-H3InstallProfile {
    param([string]$InstallRoot)
    $InstallRoot = [IO.Path]::GetFullPath($InstallRoot)
    $hardwareProfile = Get-H3InstallProfile $InstallRoot
    $config = Join-Path $InstallRoot 'config'
    [IO.Directory]::CreateDirectory($config) | Out-Null
    $path = Join-Path $config 'hardware-profile.json'
    $pending = $path + '.' + [Guid]::NewGuid().ToString('N') + '.tmp'
    try {
        [IO.File]::WriteAllText($pending, ($hardwareProfile | ConvertTo-Json), (New-Object Text.UTF8Encoding($false)))
        Move-Item -LiteralPath $pending -Destination $path -Force
    } finally { if (Test-Path -LiteralPath $pending) { Remove-Item -LiteralPath $pending } }
    if ($hardwareProfile.strategy -eq 'windows-arm64-x64-compat' -and (Test-Path -LiteralPath (Join-Path $InstallRoot 'vendor\ComfyUI\main.py'))) {
        $source = Join-Path $InstallRoot 'comfy_extensions\minimax_arm_compat\__init__.py'
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) { throw 'ARM 注意力兼容组件缺失，请重新安装完整升级包。' }
        $target = Join-Path $InstallRoot 'vendor\ComfyUI\custom_nodes\minimax_arm_compat\__init__.py'
        [IO.Directory]::CreateDirectory((Split-Path -Parent $target)) | Out-Null
        if (-not (Test-Path -LiteralPath $target) -or (Get-FileHash -LiteralPath $source).Hash -ne (Get-FileHash -LiteralPath $target).Hash) {
            Copy-Item -LiteralPath $source -Destination $target -Force
        }
    }
    return $hardwareProfile
}

if ($MyInvocation.InvocationName -ne '.') {
    if ($DetectOnly) { Get-H3InstallProfile ([IO.Path]::GetFullPath($Root)) | ConvertTo-Json }
    else { Set-H3InstallProfile $Root | ConvertTo-Json }
}
