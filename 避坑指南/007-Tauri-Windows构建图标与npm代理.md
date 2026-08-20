# 007-Tauri-Windows构建图标与npm代理

## 问题

开发 Tauri 控制面板时遇到两个构建/安装问题：

1. `npm install` 使用默认镜像超过 2 分钟无结果，且留下 npm/node 残留进程。
2. Windows 下 `tauri build` 要求存在 `src-tauri/icons/icon.ico`，并且 ico 文件头必须符合 Tauri 解析器要求。

## 现象

### npm install 卡住

```text
command timed out after 124019 milliseconds
```

处理方式：

```powershell
Stop-Process -Id <npm残留PID> -Force
npm install --proxy http://127.0.0.1:7890 --https-proxy http://127.0.0.1:7890
```

### Tauri 缺少图标

```text
`icons/icon.ico` not found; required for generating a Windows Resource file during tauri-build
```

### ico 文件头不合法

```text
failed to parse icon ... Invalid reserved field value in ICONDIRENTRY
```

原因：直接用 `.NET Icon.FromHandle(...).Save(...)` 生成的文件被 Tauri 图标解析器判定为不合法。

## 解决方案

用标准 ICO 容器结构写入 PNG 数据：

```text
ICONDIR:
reserved = 0
type = 1
count = 1

ICONDIRENTRY:
width = 64
height = 64
colorCount = 0
reserved = 0
planes = 1
bitCount = 32
bytesInRes = png.Length
imageOffset = 22
```

## 后续避坑

- Tauri Windows 项目一开始就创建 `src-tauri/icons/icon.ico`。
- 不要用 `Icon.FromHandle().Save()` 直接产出给 Tauri 使用的 ico。
- 网络慢时优先按项目约定使用代理 `127.0.0.1:7890`。
- 停止 npm 残留进程前先用 `Win32_Process.CommandLine` 确认命令行，避免误停无关进程。
