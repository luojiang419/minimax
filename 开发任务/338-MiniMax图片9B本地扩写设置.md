# [CODEX_LONG_TASK_CONTINUE_V3] MiniMax 图片官方模板接入 AI 助手

- 已接入现有 AI 助手。普通 MiniMax Image 请求依据是否有参考图选择官方文生图或编辑模板，使用现有助手模型设置和总开关。
- 本地分支为 `feat/minimax-image-local-expansion`，基线为 `0bcc998d`。
- 41 项定向用例通过。现有本地助手用 Qwen3.5‑9B Heretic 验证文生图扩写与双参考扩写，分别耗时 9.19 和 12.59 秒。记录在 `.tmp/qwen9b-workbench/official-gpu.log`。
- 模板固定在 MiniMax 上游提交 `35603d4b63949afa12cb098227fffefedf081afa`，三份原文通过上游 SHA-256 校验。优化不会根据助手建议调整生成尺寸，编辑请求校验参考图编号与选定画幅。
- 已同步本机工作区并通过工作台内置功能重启 Web 服务。新进程 PID 38372，图片工作流接口返回 200，助手处于启用状态，Web 图片页已载入官方模板标识。
