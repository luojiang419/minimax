# 018-Tauri控制面板首版收口

生成时间：2026-08-05  
当前模块：Tauri 高性能桌面控制面板首版收口

## 已完成内容

1. 已新增 `control-panel` Tauri 桌面控制面板工程。
2. 已实现 Rust 后端服务托管命令：
   - `start_service`
   - `stop_service`
   - `restart_service`
   - `service_status`
   - `system_resources`
   - `open_workbench`
   - `open_service_log`
   - `copyable_addresses`
3. 已实现桌面 UI：
   - 服务控制
   - 运行状态
   - 系统资源
   - 可用地址
4. 已新增启动脚本：
   - `scripts/start_control_panel.ps1`
5. 已完成 Tauri release 构建：
   - `control-panel/src-tauri/target/release/minimax-h3-control-panel.exe`
6. 已完成轻量启动冒烟：
   - Tauri exe 可启动并保持运行
   - 冒烟结束后已关闭 Tauri 控制面板进程
   - 未通过控制面板点击启动服务
7. 已完成大模块备份：
   - `backup/v008-tauri-control-panel`
8. 已记录踩坑文档：
   - `避坑指南/007-Tauri-Windows构建图标与npm代理.md`

## 当前修改到哪个模块

当前完成的是桌面控制面板首版。  
下一步应做完整 GUI 闭环测试和系统托盘/单实例增强。

## 具体修改的代码前后对比

### 修改前

```text
minimax 项目只有 Web 面板和 scripts/start_web.ps1。
没有 Tauri 桌面壳。
没有桌面托管服务进程的能力。
```

### 修改后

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
scripts/start_control_panel.ps1
```

核心行为：

```text
Tauri 前端 -> window.__TAURI__.core.invoke -> Rust command
Rust command -> .venv\Scripts\python.exe -m app.server
日志 -> logs\control-panel-service.log
工作台 -> http://127.0.0.1:7860
```

## 验收结果

依赖安装：

```powershell
npm install --proxy http://127.0.0.1:7890 --https-proxy http://127.0.0.1:7890
```

构建：

```powershell
npm run build
```

结果：

```text
Finished release profile
Built application at:
G:\data\app\minimax\control-panel\src-tauri\target\release\minimax-h3-control-panel.exe
```

轻量启动冒烟：

```text
启动冒烟通过：进程已启动并关闭，PID=76380
```

缓存审计：

```text
control-panel/node_modules: 0.01GB
control-panel/src-tauri/target: 1.17GB
```

未超过 20GB，保留可复用构建缓存。

## 当前服务状态

最终检查时发现当前已有 Web/ComfyUI 服务监听：

```text
7860：已监听，PID 72472
8188：已监听，PID 73220
```

关联进程链：

```text
58608: G:\data\app\minimax\.venv\Scripts\python.exe -m app.server
72472: C:\Users\jiang\AppData\Local\Programs\Python\Python312\python.exe -m app.server
14460: G:\data\app\minimax\.venv\Scripts\python.exe vendor\ComfyUI\main.py ...
73220: C:\Users\jiang\AppData\Local\Programs\Python\Python312\python.exe vendor\ComfyUI\main.py ...
```

同目录存在另一份快照 `017-服务启动与验证.md`，记录了服务启动和接口验证。为避免误停外部/并行启动的服务，本轮未杀掉这些进程。

## 待办清单（未完成）

- [ ] 做完整 GUI 闭环测试：打开控制面板、点击启动、打开工作台、停止服务。
- [ ] 增加系统托盘。
- [ ] 增加关闭行为设置。
- [ ] 增加单实例锁。
- [ ] 增加正式 release 同步脚本或构建流程。
- [ ] 若需要 API Key 管理，先给 minimax 后端补鉴权消费逻辑，再做桌面 Key 管理。

## 下一步要做什么

下一步建议先处理系统托盘和单实例，再做完整 GUI 闭环测试；当前首版 Tauri 控制面板已经可以构建和启动。
