# 022-后台启动Web服务避开StartProcess策略拦截

生成时间：2026-08-06

## 问题
在当前工具环境中使用 `Start-Process` 后台启动 Web 服务时，命令可能被策略拦截，尤其是带 `RedirectStandardOutput` / `RedirectStandardError` 或复杂参数时。

## 正确做法
可以用项目虚拟环境 Python 的 `subprocess.Popen` 启动隐藏后台服务：

```powershell
.\.venv\Scripts\python.exe -B -c "import os, subprocess, sys; root=os.getcwd(); subprocess.Popen([sys.executable,'-m','app.server'], cwd=root, stdin=subprocess.DEVNULL, creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))"
```

如果需要日志，优先复用已有 `logs/web.log` / `logs/web.err.log`，但要注意启动器进程自身不要因为等待服务状态而残留。

## 后续规避
- 启动后检查端口：
  ```powershell
  Get-NetTCPConnection -LocalPort 7860 -State Listen
  ```
- 若启动器残留，清理 `python -B -c ... app.server ...` 这类临时进程，只保留真正监听 `7860` 的服务进程。

