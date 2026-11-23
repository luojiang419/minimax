# 002-重启后避免系统Python残留进程

## 现象

开发和测试时可能同时出现两类本项目进程：

```text
G:\data\app\minimax\.venv\Scripts\python.exe -m app.server
C:\Users\jiang\AppData\Local\Programs\Python\Python312\python.exe -m app.server
```

或 ComfyUI 后端也可能出现类似情况。

## 判断方式

不要只看 `ExecutablePath`。Windows venv 进程有时会拉起基础 Python 子进程，关键要看：

- 父进程是否来自本项目 `.venv`
- 日志是否显示使用了 `.venv` 中的包
- ComfyUI 日志中的 `pytorch version` 和 `Device` 是否正确

本轮观察到：

```text
4160  G:\data\app\minimax\.venv\Scripts\python.exe ... ComfyUI\main.py
50960 C:\Users\jiang\AppData\Local\Programs\Python\Python312\python.exe ... ComfyUI\main.py
```

其中 `50960` 的父进程是 `4160`，且日志显示：

```text
pytorch version: 2.11.0+cu128
Device: cuda:0 NVIDIA GeForce RTX 4070 Ti SUPER
[Prompt Server] web root: G:\data\app\minimax\.venv\Lib\site-packages\...
```

这类情况是可接受的，不需要继续清理。

## 真实风险

- `127.0.0.1:7860` 或 `127.0.0.1:8188` 被旧进程占用。
- 新代码改完后，浏览器仍访问旧代码。
- 依赖可能不是 `.venv` 内的版本，导致接口、节点或 CUDA 行为不一致。

## 处理方式

查看本项目相关 Python 进程：

```powershell
Get-CimInstance Win32_Process |
  Where-Object { $_.Name -like 'python*' -and $_.CommandLine -like '*minimax*' } |
  Select-Object ProcessId,CommandLine
```

Web 服务只保留 `.venv` 启动的进程：

```text
G:\data\app\minimax\.venv\Scripts\python.exe -m app.server
```

重启时优先使用：

```powershell
.\scripts\start_web.ps1
```

## 本轮处理结果

发现旧 Web 进程后，已清理并用 `.venv` 重新启动 Web 服务。ComfyUI 的基础 Python 子进程经父进程和日志确认属于 `.venv` 启动链路，后续状态接口和生成测试均通过。
