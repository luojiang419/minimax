# Windows PowerShell 继承新版模块路径导致签名检查失败

表现：从 PowerShell 7 或其子进程启动 `powershell.exe`，`Get-AuthenticodeSignature` 提示找到了命令但无法自动加载 `Microsoft.PowerShell.Security`，导致真实 Microsoft 签名文件被构建流程误判为验证失败。

根因：子进程继承了 PowerShell 7 的 `PSModulePath`，Windows PowerShell 5.1 自动加载到了不兼容的新版模块。文件本身的签名有效，不能为绕过错误而取消签名门禁。

解决：在独立参数脚本中，显式加载当前 `$PSHOME/Modules/Microsoft.PowerShell.Security/Microsoft.PowerShell.Security.psd1`，再通过 `-LiteralPath` 检查文件；调用方使用 `-File` 和结构化参数传递路径，不把文件名拼入脚本源码。

验证：2026-10-26，直接使用 PowerShell 7 检查下载的 VC++ 安装程序为 Valid/Microsoft Corporation；原 Windows PowerShell 自动加载失败，改用 `scripts/installer/verify_microsoft_signature.ps1` 后同一文件通过，仍保留签名失败即停止构建的规则。
