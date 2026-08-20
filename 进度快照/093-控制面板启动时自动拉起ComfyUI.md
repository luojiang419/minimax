# 进度快照 093：控制面板启动时自动拉起 ComfyUI

## 已完成内容

- 将控制面板“启动”命令改为完整启动链路：先启动或复用 MiniMax H3 Web，再等待 `127.0.0.1:7860` 就绪，随后调用 `POST /api/comfy/start`。
- `/api/comfy/start` 会等待 ComfyUI 启动、`8188` 可访问，并检查 H3 与 SageAttention 节点；只有这些检查通过后，控制面板才返回启动成功。
- Web 服务已经运行时，启动链路仍会补充检查并启动 ComfyUI，避免只启动 Web、不启动 ComfyUI。
- 等待 Web 和 ComfyUI 期间不持有服务状态互斥锁，避免阻塞控制面板状态轮询。
- 增加端口就绪等待单元测试。
- 版本从 `0.2.16` 递增到 `0.2.17`，同步更新 Tauri、Cargo、npm 及锁文件版本。
- 已生成 Release 产物：
  - `release/MiniMax-H3-Control-v0.2.17.exe`
  - `release/MiniMax-H3-Control.exe`

## 当前修改模块

- 控制面板 Rust 启动与服务管理模块：`control-panel/src-tauri/src/main.rs`
- 控制面板版本与发布产物。

## 代码修改前后对比

### 修改前

```rust
let child = command.spawn()?;
service.child = Some(child);

Ok(CommandResult {
    message: "已启动 MiniMax H3 Web 服务".to_string(),
    status: build_status(&mut service),
    ..
})
```

启动命令只拉起 `app.server` 并立即返回；ComfyUI 要等首次生成任务或打开画布时才启动。

### 修改后

```rust
service.child = Some(child);
drop(service);

wait_for_web_ready(Duration::from_secs(30))?;
let backend = post_json("/api/comfy/start", "{}")?;

Ok(CommandResult {
    message: format!("MiniMax H3 Web 已运行；{backend_message}"),
    status: build_status(&mut service),
    ..
})
```

现在点击控制面板“启动”会等待 Web、ComfyUI 和 H3 节点全部就绪后再返回成功。

## 验证结果

- `cargo fmt --check`：通过。
- Rust 单元测试：4 项通过，0 失败。
- Python 全量回归：30 项通过，0 失败。
- `POST /api/comfy/start` 实机验证：返回 `ok: true`，H3 与 SageAttention 节点可用。
- `npm run build`：Release 编译成功。
- Release 文件版本：`0.2.17`。
- Release SHA-256：`438A23E76D5F773DF68B5A0ECDB2CE296B523B9715DAEF7138E3D8C0F249D8DD`。

## 待办清单

- 功能开发与编译已完成，无代码待办。
- 当前仍运行旧版 `MiniMax-H3-Control-v0.2.16.exe`，且有生成队列；为避免中断任务，本轮未强制关闭或重启。需要在合适时机退出旧版并运行 `release/MiniMax-H3-Control-v0.2.17.exe`。

## 下一步

- 等当前生成队列允许重启时，关闭 `v0.2.16` 控制面板并启动 `v0.2.17`。
- 在新版停止全部服务后点击“启动”，确认按钮完成后 `8188/system_stats` 已可访问，且界面显示 H3 节点正常。

