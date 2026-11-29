# 桌面状态读取 AbortSignal 兼容补丁

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：两项旧内核兼容修复、累计安装器、包内验收及交付凭据全部完成。
- 下一步：用户将新目录中的安装器复制到目标机器，退出托盘后覆盖原安装目录，检查服务状态和助手模型列表。
- TODO：无。
- 最近验证：本轮模型下载页 8 项、发布约束 57 项和实际包内 219 项回归通过；687 项应用载荷、285 项 Web 哈希、60 组累计能力和完整依赖约束通过。上一轮 AbortSignal 修复保持通过。
- 分支：`fix/workbench-status-abortsignal`，基线 `d18404cd3c8320bca606d68bc5d8434eafcae0a5`；修复源码 `006aedca`，测试断言修正 `b52d05da`。
- 阻塞：无。只交付本地补丁，不安装到本机，不上传魔塔或更新公开发布索引。

## 范围与验收

- 沿用任务 357 已验收 0.4.198，包含最新公开 0.4.197 累计能力和隐藏实验分辨率、LoRA 导入改动；主工作区既有修改不带入补丁。
- 用 AbortController 合并取消信号，保留超时原因和手动刷新抢占行为；不依赖 AbortSignal.any。
- 正式版本保持 0.4.198，更新桌面资源缓存标记。
- 实际安装器须经过依赖约束、累计能力检查、全应用载荷和 Web 哈希校验，直接使用包内代码与网页执行相关回归。

## 补丁产物

- 标准构建入口：`scripts/installer/build_workbench.ps1`。
- 安装器：`release/workbench-status-fix-0.4.198/MiniMax-H3-Workbench-Setup-0.4.198.exe`，37,475,945 字节。
- SHA-256：`5f07b301e99364bc5a34b5ed07f13817eec4efe7ae68925454015dc7ff1c8c9e`。
- 构建日志、解包日志、包内验证脚本及回归日志在主工作区 `.tmp/status361/`；包内验证基于任务 357 的已验收流程，并添加禁用 AbortSignal.any 的回归。
- 同目录 `交付说明.md`、`SHA256SUMS.txt`、`h3-build-receipt.json`、`package-verification.json` 提供使用步骤和验收凭据。没有执行真实 GPU 生成，也未在目标机器实际安装；旧内核行为通过禁用 AbortSignal.any 的浏览器测试验证。
- Git 只做本地提交；当天 GitHub 同步记录已存在，未再次推送。主工作区既有修改和运行中的本机服务保持原样。

## 模型菜单兼容追加修复

- 用户在同一目标机器反馈 `.lad-variant-menu:popover-open` 不是合法选择器，沿用本任务和隔离分支继续修复。
- 已复现旧内核目录读取失败；模型菜单完整改用 dialog/showModal/close/open，避免仅替换选择器后点击菜单继续报错。
- 源码模型页 8 项回归通过，覆盖 1280/540 px、旧内核和现代内核、键盘/外部关闭、焦点、版本选择、下载/取消/删除；追加样式修正后的菜单 4 项检查通过，并人工查看两种宽度截图。
- 累计能力组和原有能力约束不删除；版本菜单检查从不兼容的 showPopover 标识更新为 dialog、showModal、close 与 open 状态检查。
- 新交付目录：`release/workbench-webview-fix-0.4.198`。原 `workbench-status-fix-0.4.198` 已交付产物保持原样。
- 新安装器 37,475,998 字节，SHA-256 `76397373fe7415acf1939f156f6d8af5dc90801057f4245141b769ad020ec89e`。修复源码 `b998673c`，累计约束实现更新 `104d3634`。
- 57 项发布约束回归通过；标准安装器构建与构建凭据复核通过。
- 实际包内 219 项回归全部通过，包括同时禁用 AbortSignal.any、Popover API 及选择器的模型页测试；原有服务状态、下载/取消/删除、版本选择下载目标、低显存标准视频、图片与助手生命周期保持通过。
- 新目录中的 `交付说明.md`、`SHA256SUMS.txt`、`package-verification.json`、`delivery-verification.json` 记录应用方式与验收结果；仍未在目标机器实际安装，未运行真实 GPU 生成。
