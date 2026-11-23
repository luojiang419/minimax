# 050 - Tauri 构建缓存保留旧工作区路径

## 现象

项目从 `G:\data\app\minimax` 移动到 `G:\app\minimax` 后，`cargo check` 或 Tauri 构建仍访问旧目录，导致文件不存在、构建脚本输出路径错误等异常。

## 原因

`control-panel/src-tauri/target` 中的 Rust 增量编译产物和构建脚本元数据包含旧工作区的绝对路径。移动源码目录不会自动刷新全部缓存条目。

## 解决方法

在 `control-panel/src-tauri` 下执行：

```powershell
cargo clean
cargo check
```

本次 `cargo clean` 清理约 5.8 GiB 旧构建缓存，随后检查恢复正常。

## 后续规避

- 项目移动盘符或根目录后，首次 Rust/Tauri 构建前先检查报错中是否出现旧绝对路径。
- 仅在确认路径缓存污染时执行 `cargo clean`，正常迭代保留 `target` 以复用编译缓存。
- 不要手动逐个删除 `target` 内部文件，统一交给 Cargo 清理以避免残留不一致状态。

