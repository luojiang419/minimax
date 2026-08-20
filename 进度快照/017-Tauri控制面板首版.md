# 017-Tauri控制面板首版

生成时间：2026-08-05  
当前模块：Tauri 高性能桌面控制面板首版

## 已完成内容

1. 新增 `control-panel` Tauri 桌面控制面板工程。
2. 新增 Rust 后端服务托管能力：
   - 启动 `.venv\Scripts\python.exe -m app.server`
   - 停止当前控制面板托管的服务进程
   - 重启服务
   - 查询服务状态
   - 查询 `/api/status` 和 `/api/resources`
   - 打开 Web 工作台
   - 打开服务日志
   - 枚举可复制访问地址
3. 新增桌面面板 UI：
   - 服务状态、PID、托管状态
   - 启动、停止、重启、打开工作台
   - 复制地址、打开日志
   - CPU、内存、磁盘、GPU 资源显示
   - 局域网地址列表
4. 新增启动脚本：
   - `scripts/start_control_panel.ps1`
5. 已完成 release 构建验证：
   - `npm run build`
   - 产物：`control-panel/src-tauri/target/release/minimax-h3-control-panel.exe`

## 当前修改到哪个模块

新增桌面控制面板模块：`control-panel`

## 具体修改的代码前后对比

### 新增 Tauri 工程

修改前：

```text
无 control-panel 目录
```

修改后：

```text
control-panel/package.json
control-panel/package-lock.json
control-panel/src-tauri/Cargo.toml
control-panel/src-tauri/Cargo.lock
control-panel/src-tauri/build.rs
control-panel/src-tauri/tauri.conf.json
control-panel/src-tauri/src/main.rs
control-panel/src-tauri/icons/icon.ico
control-panel/src/index.html
control-panel/src/main.js
control-panel/src/styles.css
```

### 新增启动脚本

修改前：

```text
无 scripts/start_control_panel.ps1
```

修改后：

```powershell
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)
$Panel = Join-Path $Root "control-panel"

if (-not (Test-Path $Panel)) {
    throw "未找到 control-panel 目录"
}

$env:MINIMAX_ROOT = $Root
Set-Location $Panel
npm run dev
```

### Rust 后端核心能力

修改前：

```text
无桌面服务托管逻辑
```

修改后：

```rust
#[tauri::command]
fn start_service(state: tauri::State<ServiceState>) -> Result<CommandResult, String> {
    // 定位项目根目录，使用 .venv Python 后台启动 app.server
}

#[tauri::command]
fn stop_service(state: tauri::State<ServiceState>) -> Result<CommandResult, String> {
    // 只停止当前控制面板托管的服务进程，避免误杀外部进程
}

#[tauri::command]
fn service_status(state: tauri::State<ServiceState>) -> Result<ServiceStatus, String> {
    // 返回服务运行、PID、托管状态、API 检查结果
}
```

## 验收结果

已执行：

```powershell
npm install --proxy http://127.0.0.1:7890 --https-proxy http://127.0.0.1:7890
npm run build
```

构建结果：

```text
Finished release profile
Built application at:
G:\data\app\minimax\control-panel\src-tauri\target\release\minimax-h3-control-panel.exe
```

构建产物：

```text
Length: 4164608
LastWriteTime: 2026/8/5 11:20:57
```

轻量启动冒烟：

```text
启动冒烟通过：进程已启动并关闭，PID=76380
说明：仅验证 Tauri exe 可拉起，未点击启动服务，未加载 H3 模型。
```

缓存审计：

```text
control-panel/node_modules: 0.01GB
control-panel/src-tauri/target: 1.17GB
```

未超过 20GB，且属于可复用构建缓存，本次保留。

## 待办清单（未完成）

- [ ] 做一次完整 GUI 闭环测试：打开面板、点击启动、打开工作台、停止服务。
- [ ] 增加系统托盘和关闭行为设置。
- [ ] 增加单实例锁，避免重复打开多个控制面板。
- [ ] 若后续需要 OpenAI 兼容 API 鉴权，再补 API Key 管理模块；当前 minimax 后端尚未消费 API Key。
- [ ] 后续正式发版时可把 exe 同步到 `release` 目录，并按版本号递增。

## 下一步要做什么

下一步建议进入 GUI 冒烟测试模块，验证控制面板真实启动服务和停止服务的闭环。
