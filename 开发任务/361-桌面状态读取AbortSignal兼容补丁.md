# 桌面状态读取 AbortSignal 兼容补丁

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：前一轮状态修复已交付；继续修复目标机器模型列表不支持 :popover-open 的问题，累计保留前一轮修复。
- 下一步：复现旧内核选择器异常，替换模型版本菜单的 Popover API 依赖，验证后重新构建补丁。
- TODO：模型读取及版本菜单兼容、源码回归、累计安装器与包内验收、交付。
- 最近验证：Node 12 项、旧内核本机/节点/作品及超时恢复 3 项、依赖/服务控制/浏览器同步 10 项通过；包内 211 项回归通过，687 项应用载荷、285 项 Web 哈希、60 组累计能力及完整依赖约束通过。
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
