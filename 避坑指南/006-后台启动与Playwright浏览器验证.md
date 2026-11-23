# 006-后台启动与Playwright浏览器验证

记录时间：2026-08-05

## 问题 1：`Start-Job` 启动 Web 服务不持久

### 现象

使用 PowerShell：

```powershell
Start-Job -ScriptBlock { Set-Location 'G:\data\app\minimax'; & '.venv\Scripts\python.exe' -m app.server }
```

短时间内可以看到 `7860` 端口监听，但执行器进程结束后，后台 Job 启动的服务会随之消失，浏览器访问出现：

```text
net::ERR_CONNECTION_REFUSED
```

### 处理方式

使用单行 `Start-Process` 启动，避免复杂变量和引号：

```powershell
Start-Process -FilePath G:\data\app\minimax\.venv\Scripts\python.exe -ArgumentList '-m app.server' -WorkingDirectory G:\data\app\minimax -WindowStyle Hidden
```

启动后用资源接口确认：

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:7860/api/resources -TimeoutSec 5
```

## 问题 2：Playwright 包存在但内置 Chromium 未下载

### 现象

Node 中 `import('playwright')` 成功，但启动默认 Chromium 失败：

```text
Executable doesn't exist ... chromium_headless_shell...
Please run: npx playwright install
```

### 处理方式

优先使用系统浏览器通道：

```javascript
let browser;
try {
  browser = await chromium.launch({ headless: true, channel: "chrome" });
} catch (err) {
  browser = await chromium.launch({ headless: true, channel: "msedge" });
}
```

这样不需要下载 Playwright 内置浏览器，也能完成页面布局和拖拽交互验证。

## 后续建议

- 做本项目浏览器验证时，优先使用系统 Chrome/Edge 通道。
- 启动 Web 服务时优先用单行 `Start-Process`。
- 避免用 `Start-Job` 作为需要跨命令持续运行的服务启动方式。
