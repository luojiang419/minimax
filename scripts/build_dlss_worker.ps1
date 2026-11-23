param([string]$SdkDir)

$ErrorActionPreference = 'Stop'
$project = Split-Path -Parent $PSScriptRoot
$work = Join-Path $project '.tmp/dlss-native'
$sdk = Join-Path $work 'sdk'
$build = Join-Path $work 'build'
$install = Join-Path $project 'runtime/dlss'

# NVIDIA DLSS SDK v310.7.0 对应的不可变提交。
$source = 'https://raw.githubusercontent.com/NVIDIA/DLSS/a291cc7d2cc642a51566f3dfd5376f635cd1b284'
$files = [ordered]@{
    'include/nvsdk_ngx.h' = 'F6014A256F9D75CCEC1278AC6E23D596B398A76CC3960048CA1A274B378B1989'
    'include/nvsdk_ngx_defs.h' = 'EA23F33497CD274860D1C25A97644FCE807DCB0037C594547203343103FAD03E'
    'include/nvsdk_ngx_helpers.h' = '2D5661F8B5AB55E1223E485F24146274D48077E09051873826B653D4384FE7D8'
    'include/nvsdk_ngx_params.h' = '943BC8CC5CDAE03B6303016FBAD3183636F2335AE27A2D18776798C3B4EFABBC'
    'lib/Windows_x86_64/x64/nvsdk_ngx_s.lib' = '36EAB29264C2A06456BA8415F20086AEA36F0CBB314D020085CB288CC06BB9AE'
    'lib/Windows_x86_64/rel/nvngx_dlss.dll' = 'BE6E434A94CA32499515EB62CA0E6C274526055D568D0426E4C652DCDFB6EE6E'
    'LICENSE.txt' = '21B5DAEC892B12BEA692E66BC8FE45CF5902CCAF3A7B831E78050D8859881C37'
}

function Test-SdkFile($File, $Hash) {
    (Test-Path -LiteralPath $File -PathType Leaf) -and (Get-FileHash -LiteralPath $File).Hash -eq $Hash
}

foreach ($relative in $files.Keys) {
    $dest = Join-Path $sdk $relative
    if (Test-SdkFile $dest $files[$relative]) { continue }
    New-Item -ItemType Directory -Force (Split-Path -Parent $dest) | Out-Null
    $partial = "$dest.download"
    if ($SdkDir) {
        $local = Join-Path $SdkDir $relative
        if (!(Test-Path -LiteralPath $local -PathType Leaf) -and $relative.StartsWith('lib/')) {
            $local = Join-Path $SdkDir ('lib/' + (Split-Path -Leaf $relative))
        }
        Copy-Item -LiteralPath $local -Destination $partial -Force
    } else {
        & curl.exe --fail --location --silent --show-error --connect-timeout 15 --max-time 180 --retry 2 "$source/$relative" -o $partial
        if ($LASTEXITCODE) { throw "无法获取 NVIDIA DLSS SDK 文件 $relative" }
    }
    if (!(Test-SdkFile $partial $files[$relative])) { throw "NVIDIA DLSS SDK 哈希校验失败 $relative" }
    Move-Item -LiteralPath $partial -Destination $dest -Force
}

& cmake -S (Join-Path $project 'tools/dlss') -B $build -G 'Visual Studio 17 2022' -A x64 "-DDLSS_SDK_DIR=$sdk"
if ($LASTEXITCODE) { throw 'DLSS 原生组件配置失败' }
& cmake --build $build --config Release
if ($LASTEXITCODE) { throw 'DLSS 原生组件编译失败' }
& cmake --install $build --config Release --prefix $install
if ($LASTEXITCODE) { throw 'DLSS 原生组件安装失败' }
& (Join-Path $install 'minimax-dlss.exe') --probe
if ($LASTEXITCODE) { throw 'DLSS 显卡或驱动探测失败' }
