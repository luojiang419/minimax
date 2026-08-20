# 019-Tauri托盘单实例与关闭行为

生成时间：2026-08-05  
当前模块：Tauri 控制面板系统托盘、单实例、关闭行为设置

## 已完成内容

1. 已新增单实例能力：
   - 引入 `tauri-plugin-single-instance`
   - 第二次启动控制面板时不会留下新进程
   - 第二次启动会显示并聚焦已有主窗口
2. 已新增系统托盘：
   - 左键单击托盘图标显示控制面板
   - 托盘菜单包含：显示控制面板、打开 Web 工作台、停止托管服务、退出
3. 已新增关闭行为设置：
   - 默认：关闭按钮最小化到系统托盘
   - 可选：停止控制面板托管的服务并退出
   - 设置持久化到 `config/control-panel-settings.json`
4. 已新增前端设置入口：
   - `窗口行为` 面板
   - `关闭按钮` 下拉框
5. 已新增 `control-panel/.gitignore`：
   - 忽略 `node_modules/`
   - 忽略 `src-tauri/target/`
   - 忽略 `src-tauri/gen/`
6. 已完成构建验证和单实例轻量冒烟。

## 当前修改到哪个模块

当前完成的是控制面板增强模块：托盘、单实例、关闭行为设置。  
本轮没有修改 Web 生成器后端和现有作品管理功能。

## 具体修改的代码前后对比

### Cargo 依赖

修改前：

```toml
tauri = { version = "2", features = [] }
```

修改后：

```toml
tauri = { version = "2", features = ["tray-icon"] }
tauri-plugin-single-instance = "2"
```

### Rust 主程序

修改前：

```rust
tauri::Builder::default()
    .manage(Mutex::new(ManagedService::new()))
    .invoke_handler(...)
    .run(tauri::generate_context!())
```

修改后：

```rust
tauri::Builder::default()
    .plugin(tauri_plugin_single_instance::init(|app, _args, _cwd| {
        show_main_window(app);
    }))
    .manage(Mutex::new(ManagedService::new()))
    .manage(Mutex::new(load_settings()))
    .setup(|app| {
        setup_tray(app)?;
        Ok(())
    })
    .on_window_event(handle_close_requested)
    .invoke_handler(...)
    .run(tauri::generate_context!())
```

### 前端 UI

修改前：

```text
控制面板只有服务控制、运行状态、系统资源、可用地址。
```

修改后：

```html
<section class="panel settings-panel">
  <div class="panel-title">
    <span>窗口行为</span>
    <small id="settingsState">读取设置中</small>
  </div>
  <label class="select-row">
    <span>关闭按钮</span>
    <select id="closeBehaviorSelect">
      <option value="minimize_to_tray">最小化到系统托盘</option>
      <option value="stop_service_and_exit">停止托管服务并退出</option>
    </select>
  </label>
</section>
```

### 缓存忽略

修改前：

```text
control-panel 无 .gitignore。
```

修改后：

```gitignore
node_modules/
src-tauri/target/
src-tauri/gen/
```

## 验收结果

构建验证：

```powershell
npm run build
```

结果：

```text
Finished release profile
Built application at:
G:\data\app\minimax\control-panel\src-tauri\target\release\minimax-h3-control-panel.exe
```

单实例轻量冒烟：

```text
启动后存活进程数=1
首进程PID=28092
第二次启动PID=61512
```

说明：第二次启动后没有留下第二个控制面板进程，单实例生效。  
冒烟结束后已关闭控制面板进程；未点击启动服务，未加载 H3 模型。

缓存审计：

```text
control-panel/node_modules: 0.01GB
control-panel/src-tauri/target: 1.81GB
```

未超过 20GB，保留可复用构建缓存。

## 当前服务状态

最终检查时，已有 Web/ComfyUI 服务仍在运行：

```text
7860：已监听，PID 72472
8188：已监听，PID 73220
```

这些进程来自前序服务启动验证，不是本轮轻量冒烟新启动的控制面板服务。本轮未停止它们，避免打断当前可用服务。

## 待办清单（未完成）

- [ ] 做完整 GUI 闭环测试：通过控制面板点击启动、打开工作台、停止服务。
- [ ] 增加正式 release 同步脚本或打包流程。
- [ ] 后续如需要 API Key 管理，先给 minimax 后端补鉴权消费逻辑，再做桌面 Key 管理。
- [ ] 可选：托盘菜单增加当前服务状态文案或禁用态。

## 下一步要做什么

下一步建议做完整 GUI 闭环测试；如果当前 `7860/8188` 外部服务仍在运行，需要先确认是否允许停止这些旧进程，否则控制面板会识别为“外部进程”并拒绝强杀。
