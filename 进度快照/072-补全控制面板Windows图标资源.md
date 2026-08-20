# 072 - 补全控制面板 Windows 图标资源

生成时间：2026-08-08 10:12

## 已完成内容

- 确认旧 `icon.ico` 仅含 64×64 单一尺寸，EXE 有图标但 Windows 任务栏显示通用图标。
- 新增可复现的图标构建脚本。
- 生成 16/20/24/32/40/48/64/128/256 九种 ICO 图层。
- 补充 32、128、256、512 PNG 图标资源。
- 在 Tauri bundle 配置中显式声明图标列表。
- 在 Tauri `setup` 中对主窗口再次显式调用 `set_icon`。

## 当前模块和修改文件

- 当前模块：Windows 图标资源与窗口图标设置，代码完成，待发布验证。
- `scripts/build_control_panel_icons.py`
- `control-panel/src-tauri/icons/icon-source.png`
- `control-panel/src-tauri/icons/icon.ico`
- `control-panel/src-tauri/icons/32x32.png`
- `control-panel/src-tauri/icons/128x128.png`
- `control-panel/src-tauri/icons/128x128@2x.png`
- `control-panel/src-tauri/icons/icon.png`
- `control-panel/src-tauri/tauri.conf.json`
- `control-panel/src-tauri/src/main.rs`

## 代码前后对比 / Diff

修改前：

```text
icon.ico：仅 64×64
Tauri bundle.icon：未声明
主窗口：依赖默认隐式图标
```

修改后：

```text
icon.ico：16～256 共 9 个尺寸
Tauri bundle.icon：显式声明 ICO/PNG
主窗口：window.set_icon(default_window_icon)
```

## 验证命令与结果

```text
Pillow 读取 ICO sizes：9 个预期尺寸全部存在
32×32、256×256 PNG 视觉检查：H3 图标正常
Python compileall：通过
Rust test：2 passed
Rust fmt：通过
```

## 待办清单

- [ ] 版本递增并构建新版发布程序。
- [ ] 启动新版本化 EXE，验证任务栏图标。
- [ ] 全局回归、备份和最终快照。

## 下一步

发布 0.2.13，使用全新 EXE 文件名绕开 Windows 旧路径图标缓存并实测任务栏。

## 已知避坑和恢复说明

- 仅检查 EXE 能否提取图标不足以证明任务栏会显示；必须包含小尺寸 ICO 图层并检查实际窗口。
- Windows 可能缓存相同 EXE 路径的旧图标，验证时优先启动新的版本化文件名。
