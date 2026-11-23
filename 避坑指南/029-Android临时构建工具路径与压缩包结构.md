# Android 临时构建工具路径与压缩包结构

## 现象

首次组装 Android 本机构建环境时，Android command line tools 压缩包已成功解压，但复制命令找不到 `sdkmanager.bat`。随后第一次 Gradle 调用也因为工作目录切换到 `android-app/` 而找不到根目录 `.tmp/android-build`。

## 原因

- `commandlinetools-win` 压缩包实际包含 `cmdline-tools/` 顶层目录；目标 SDK 结构应为 `sdk/cmdline-tools/latest/` 的内容，而不是把通配符作为 `-LiteralPath` 传给 `Copy-Item`。
- Gradle 构建的工作目录是 `android-app/`，相对路径 `.tmp/android-build` 会错误解析成 `android-app/.tmp/android-build`。
- PowerShell 在外部命令路径不存在时可能只输出错误，`$LASTEXITCODE` 未必反映这次失败；不能只依赖该变量。

## 处理方式

```powershell
$toolRoot = 'G:\data\app\minimax\.tmp\android-build'
$sdkRoot = Join-Path $toolRoot 'sdk'
$gradle = Join-Path $toolRoot 'gradle-8.9\bin\gradle.bat'
if (!(Test-Path -LiteralPath $gradle)) { throw "Gradle not found: $gradle" }
```

复制解压内容时用 `-Path (Join-Path $sourceDir '*')` 展开通配符，不要对通配符使用 `-LiteralPath`。

## 后续规则

- 临时 SDK/Gradle 工具统一放项目根目录 `.tmp/android-build`，构建时使用绝对路径。
- 调用外部构建工具前先用 `Test-Path` 验证可执行文件。
- APK 已归档到 `release/` 后，删除临时下载目录，避免大体积 SDK 长期占用项目空间。

