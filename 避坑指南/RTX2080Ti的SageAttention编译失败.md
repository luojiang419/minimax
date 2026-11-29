# RTX 2080 Ti 的 SageAttention 编译失败

表现：2080 Ti 22GB 用户在 H3 的 `SamplerCustomAdvanced` 报 `RuntimeError: PassManager::run failed`。堆栈依次进入 KJNodes、`sageattention/core.py:159`、`sageattn_qk_int8_pv_fp16_triton`，最后在 Triton `make_ttgir` 编译阶段失败。

原因：当前依赖快照的 SageAttention `auto` 对 SM75 选择 Triton 内核；该用户环境无法编译该内核。2080 Ti 即使扩容至 22GB，架构仍为 SM75。不能据此判定显存不足，也不应直接更换整套 CUDA/PyTorch。

处理：设置加速方案为「标准 Attention」。源码按 SM75 适配有效模式：`sage_attention` 使用 `standard`，`turbo_8step_sage` 使用 `turbo_8step`。设置读取、显式工作流、节点检查及自动策略使用同一映射，保留用户保存的偏好、原有 LoRA、步数和分辨率。兼容规则针对当前依赖，未来更换 SM75 内核后需要重新实测。

验证：专项回归覆盖真实 nvidia-smi 输出解析、SM75 默认/设置/环境变量、工作流图、Turbo 保留、节点检查、策略报告及其他显卡行为。本机没有 2080 Ti，尚无该卡真实完整视频生成验收。任务文档：`开发任务/361-RTX2080Ti的SageAttention编译兼容.md`。
