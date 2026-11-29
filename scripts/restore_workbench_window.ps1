param([string]$InstallRoot = '', [string]$ReportPath = '')

$ErrorActionPreference = 'Stop'
if (-not $InstallRoot) { $InstallRoot = Split-Path -Parent $PSScriptRoot }
$InstallRoot = [IO.Path]::GetFullPath($InstallRoot.Trim('"'))
$targetExe = Join-Path $InstallRoot 'MiniMax-H3-Workbench.exe'
if (-not (Test-Path -LiteralPath $targetExe -PathType Leaf)) {
    $InstallRoot = [IO.Path]::GetFullPath((Read-Host '请输入工作台安装目录').Trim('"'))
    $targetExe = Join-Path $InstallRoot 'MiniMax-H3-Workbench.exe'
}
if (-not $ReportPath) {
    $ReportPath = Join-Path ([Environment]::GetFolderPath('Desktop')) ('MiniMaxH3-窗口恢复-' + (Get-Date -Format 'yyyyMMdd-HHmmss') + '.txt')
}
Add-Type -AssemblyName System.Windows.Forms
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Collections.Generic;
using System.Runtime.InteropServices;
public static class WorkbenchWindow {
    public delegate bool EnumProc(IntPtr h, IntPtr data);
    [StructLayout(LayoutKind.Sequential)] public struct Rect { public int Left,Top,Right,Bottom; }
    public class Info {
        public long Handle; public uint ProcessId; public string Title;
        public bool Visible,Minimized; public int Cloaked; public Rect Bounds;
    }
    [DllImport("user32.dll")] static extern bool EnumWindows(EnumProc callback,IntPtr data);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out uint pid);
    [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetWindowText(IntPtr h,StringBuilder text,int count);
    [DllImport("user32.dll")] static extern bool IsWindowVisible(IntPtr h);
    [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr h,out Rect rect);
    [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h,int attribute,out int value,int size);
    [DllImport("user32.dll")] static extern bool ShowWindowAsync(IntPtr h,int command);
    [DllImport("user32.dll")] static extern bool SetWindowPos(IntPtr h,IntPtr after,int x,int y,int width,int height,uint flags);
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr h);
    public static Info[] Read(uint[] processIds) {
        var ids=new HashSet<uint>(processIds); var result=new List<Info>();
        EnumWindows((h,data)=>{
            uint pid; GetWindowThreadProcessId(h,out pid);
            if (!ids.Contains(pid)) return true;
            var text=new StringBuilder(1024); GetWindowText(h,text,text.Capacity);
            if (!text.ToString().StartsWith("MiniMax H3 ")) return true;
            Rect bounds; GetWindowRect(h,out bounds); int cloaked;
            DwmGetWindowAttribute(h,14,out cloaked,4);
            result.Add(new Info { Handle=h.ToInt64(),ProcessId=pid,Title=text.ToString(),Visible=IsWindowVisible(h),
                Minimized=IsIconic(h),Cloaked=cloaked,Bounds=bounds }); return true;
        },IntPtr.Zero);
        return result.ToArray();
    }
    public static void Show(long handle,int x,int y,int width,int height) {
        var h=new IntPtr(handle); ShowWindowAsync(h,9); ShowWindowAsync(h,5);
        SetWindowPos(h,IntPtr.Zero,x,y,width,height,0x44); SetForegroundWindow(h);
    }
}
'@
$processes = @(Get-CimInstance Win32_Process -Filter "Name='MiniMax-H3-Workbench.exe'" | Where-Object {
    $_.ExecutablePath -and [string]::Equals($_.ExecutablePath,$targetExe,[StringComparison]::OrdinalIgnoreCase)
})
$ids = [uint32[]]@($processes | ForEach-Object ProcessId)
$before = @([WorkbenchWindow]::Read($ids))
$area = [Windows.Forms.Screen]::PrimaryScreen.WorkingArea
$width = [Math]::Min(1200,$area.Width - 40)
$height = [Math]::Min(820,$area.Height - 40)
$x = $area.Left + [int](($area.Width - $width)/2)
$y = $area.Top + [int](($area.Height - $height)/2)
foreach ($window in $before) { [WorkbenchWindow]::Show($window.Handle,$x,$y,$width,$height) }
Start-Sleep -Milliseconds 500
$after = @([WorkbenchWindow]::Read($ids))
$data = [ordered]@{ Time=(Get-Date).ToString('o'); InstallRoot=$InstallRoot;
    Processes=@($processes | Select-Object ProcessId,ExecutablePath); Before=$before; After=$after }
$data | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $ReportPath -Encoding UTF8
if ($before.Count) { Write-Host '已向现有工作台窗口发送恢复、显示和居中请求，没有停止后台服务。' }
else { Write-Host '未找到该安装目录的工作台主窗口；窗口状态报告已保存。' }
Write-Host "报告：$ReportPath"
