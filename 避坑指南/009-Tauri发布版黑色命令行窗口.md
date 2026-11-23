# 009-Tauri发布版黑色命令行窗口

## 问题

Tauri/Rust 控制面板发布版 exe 运行时出现一个额外的黑色命令行窗口。

## 原因

Rust Windows 程序如果没有声明 GUI 子系统，release exe 可能按 Console 子系统启动，从而弹出黑色命令行窗口。

## 解决方案

在 `src-tauri/src/main.rs` 文件最顶部加入：

```rust
#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
```

然后重新构建 release：

```powershell
npm run build
```

## 验证方式

读取 exe 的 PE Optional Header Subsystem 字段：

```text
Subsystem: 2
Name: Windows GUI
```

注意 PE32+ 的 Subsystem 偏移是 Optional Header 起始后的 `+68`；PE32 是 `+92`。偏移写反会读出错误结果。

## 后续避坑

- 新建 Tauri Windows 桌面程序时，入口文件一开始就加 `windows_subsystem = "windows"`。
- 该属性只对 `not(debug_assertions)` 生效，开发调试仍可保留控制台行为。
- 如果是服务子进程弹窗，另查 `CommandExt::creation_flags(0x08000000)`；这和主 exe 的 GUI 子系统不是同一个问题。
