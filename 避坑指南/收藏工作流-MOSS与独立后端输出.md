# 收藏工作流与独立后端接入

已于 2026-11-01 在任务268真实验证。

- MOSS 作者原图保存节点为732，而工作台图片读取约定为8；必须在适配时映射输出节点，否则后端成功出图却被工作台判为无输出。
- 第三方节点源码中的 src/models 是代码，不能按目录名 models 整体排除。依赖包按权重后缀排除模型，保留 Python 源码。
- 当前兼容快照使用 diffusers 0.35.2。0.42.1 会在现有 huggingface_hub 组合中触发 httpx 导入错误，不能把失败试验的 dist-info 带入快照。
- 视频 history 中 LoadVideo 的输入预览可能先于最终输出；必须筛 type=output，并约束路径在该独立后端的 output 根目录，不能用生产后端的全局目录或最新文件兜底。
- 原 H3 后端和独立后端可能使用不同项目根目录。外部模型别名必须由执行后端对应的注册表解析，不能只在前端目录登记后假设全局有效。
- 作者 Director/Guide 是时间线与编码器规范化链；可选 Prompt Forge 的界面生成和 Apply 操作不等于任务排队时自动执行润色。真实助手与 Director/Guide 均需留下来源与执行凭据。
- 回归测试导入 app.server 会执行未完成任务恢复逻辑；与真实推理并行时，必须设置独立 MINIMAX_IMAGE_STUDIO_DIR 与 MINIMAX_JOB_DATABASE_FILE，避免真实任务被测试进程标为重启失败。
- Windows PowerShell 5 执行含中文脚本需要 UTF-8 BOM；复杂 Python -c 字符串还可能丢失双引号。使用单独 Python 入口设置环境并启动 uvicorn，避免生成输出目录解析错误。

验证包含 MOSS Caption/Layout、双采样高清链、H3 FL/Ref、Krea V5、ZIT Pro、Moody补帧与SeedVR2增强。最小样例验证不等同全4K画质验收。
