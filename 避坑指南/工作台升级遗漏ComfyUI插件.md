# 工作台升级遗漏 ComfyUI 插件

表现：开发机正常，分发后的工作台提示缺少 `H3MemoryOptimization`、`H3AIMDOResidencyLimiter`、`MiniMaxCloneDepthControlApply`。工作台版本相同也可能发生。

根因：插件位于忽略提交的 `vendor/ComfyUI/custom_nodes`，轻量升级包只更新应用源码，插件没有分发。显存保护扩展到普通生成后，用户首次用到这些节点；旧检查还把显存优化与深度控制错误绑定。

解决：发布固定版本节点包及必要的 ComfyUI/Python 兼容包到魔塔；升级包携带校验清单，Web 启动先自动检查，下载与逐文件校验完成后再安装。齐全时离线复用，普通生成和深度任务分别检查节点。Program Files 中的项目后端目录也必须允许依赖管理器写入。安装前确认正在运行的后端属于本项目且队列空闲。

验证：0.4.125 公开下载恢复测试通过；同版本缺插件只修复节点；Web 启动实际经历 `preparing_dependencies → stopped → starting → ready`。恢复后节点注册及 4 步真实分块成片、ffprobe、完整解码均通过。详细证据见 `开发任务/143-H3依赖自动补齐与升级发布.md`。

防止复发：所有升级通过固定 `h3-bootstrap-files.iss` 携带补齐源码及完整清单。`check_h3_release.py` 拒绝漏入口、增量清单、夹带大型依赖或过期运行时暂存；构建凭据绑定安装包及依赖清单，发布入口在任何应用上传前校验魔塔依赖。项目 `AGENTS.md` 与 `scripts/installer/H3依赖发布说明.md` 保存长期约束，用户跨版本升级不依赖上一版补丁。

2026-10-22 FastH3 回归：完整快照首次恢复暴露 KJNodes 遗漏，导致已有 SageAttention 节点缺失。已在 `20261021-vsa-2` 同时包含完整 KJNodes 和 VSA 节点，并让 H3/Qwen 清单引用同一完整后端。模拟 0.20.0 缺插件安装后真实注册六类必需节点，第二次检查禁止联网仍通过；公开依赖整包下载 SHA-256 校验通过。
