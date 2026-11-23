[CODEX_LONG_TASK_CONTINUE_V3]

# 当前视频 LoRA 加载验证

- 当前状态：按用户“先暂时不管 LoRA”要求暂停；已定向取消本轮唯一验证任务，未修改产品代码。原配置 SageAttention、额外 LoRA 关闭已恢复，ComfyUI 队列空闲。
- 下一步：仅在用户恢复本任务后继续。已有真实提交及工作流证据，不要将取消的测试当成成片验收通过。
- TODO：Turbo 自动挂载；额外 LoRA 叠加；Ref2VA 对应 LoRA；视频解码与配置恢复。
- 最近验证：`tests/test_turbo_auto_loading.py tests/test_sage_attention.py tests/test_nsfw_model.py`：35 passed、16 subtests passed，22.46 秒。本机三个 LoRA 及 FL2VA/Ref2VA 权重存在，运行后端可列出三个 LoRA。
- branch/commit：现有共享工作区 `release/workbench-0.4.149-modelscope` / `619993b`；保留全部已有修改。当天 GitHub 同步标记已存在，本次不联网同步。
- 限制：用户尚未指定自定义 LoRA 文件；本轮先验证现有内置方案，不将图接线或模型下拉列表当成实际加载成功。

## 暂停证据

真实任务 `0e7ae074-c9b3-462e-87b7-eaddf5b55898`，ComfyUI prompt `f0722d94-7e4b-4f19-8fb9-75707db776fe`。API 任务快照确认为 `turbo_8step` / 8 步，实际工作流包含 `LoraLoaderModelOnly`，已进入采样准备，但用户切换任务时尚未产生成片。调用该任务的 DELETE 接口定向取消，最终状态 `canceled`，队列为空，验证脚本已退出。证据保存于 `outputs/lora-validation-20261021/turbo/`。产品 LoRA 实际效果仍未完成本轮验收。

## 验收方式

使用简单帆船场景、608×352、1 秒短视频降低验证成本。仅临时更改必要配置字段；API 捕获任务配置后立即恢复字段。保存 API 任务、实际 ComfyUI 工作流/历史、独立日志片段和 ffprobe/ffmpeg 验证结果至 `outputs/lora-validation-20261021/`。不下载模型、不修改用户权重或现有任务。
