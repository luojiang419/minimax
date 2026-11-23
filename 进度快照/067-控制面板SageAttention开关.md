# 067 - 控制面板 SageAttention 开关

生成时间：2026-08-08 09:32

## 已完成内容

- 控制面板设置模型新增 `sage_attention_enabled`，默认开启并持久化到原设置 JSON。
- Rust 使用 `#[serde(default)]` 兼容旧设置文件，原关闭行为不会丢失。
- 新增 `set_sage_attention_enabled` Tauri 命令。
- 设置页新增“生成加速 / SageAttention”开关与说明。
- 开关保存后提示“下一次提交生效”，不取消旧任务、不强制重启。
- 切换后刷新 H3 节点状态，使缺失依赖能立即显示。

## 当前模块和修改文件

- 当前模块：控制面板设置页。
- `control-panel/src/index.html`
- `control-panel/src/main.js`
- `control-panel/src/styles.css`
- `control-panel/src-tauri/src/main.rs`

## 代码前后对比 / Diff

修改前：

```rust
struct PanelSettings {
    close_behavior: String,
}
```

修改后：

```rust
#[serde(default)]
struct PanelSettings {
    close_behavior: String,
    sage_attention_enabled: bool,
}
```

前端新增 `role="switch"` 的 `#sageAttentionToggle`，保存调用 `set_sage_attention_enabled`。

## 验证命令与结果

```text
node --check control-panel/src/main.js：通过
cargo fmt -- --check：通过
cargo test -q：1 passed
```

Rust 测试确认仅含旧 `close_behavior` 的 JSON 可以正常读取，且 SageAttention 自动默认为开启。

## 待办清单

- [ ] “打开工作台”右侧增加“打开画布”。
- [ ] 官方画布保存可见的 H3 Sage 工作流。
- [ ] 重启并进行真实节点、设置持久化与 UI 检查。
- [ ] 版本递增、release 构建、备份和缓存清理。

## 下一步

实现 `open_canvas`，并准备 ComfyUI 可见工作流以核对 Sage 节点接线。

## 已知避坑和恢复说明

- 新开关只决定新 prompt 是否包含节点，队列里已经创建的任务保持提交时配置。
- 旧版控制面板进程尚在运行；源码测试通过，最终统一发布新版并切换。
