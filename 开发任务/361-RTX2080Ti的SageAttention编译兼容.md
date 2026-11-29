# RTX 2080 Ti 的 SageAttention 编译兼容

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：源码修复及回归已完成；主目录已应用对应 SM75 修改并保留原 ARM 适配。尚未打包发布。
- 下一步：用户现有安装选择「标准 Attention」重新提交；后续发版从累计发布基线合入本修复，按项目发布流程验收。
- TODO：本次源码交付无剩余项；2080 Ti 真机完整生成及安装包发布尚未执行。
- 最近验证：隔离分支专项、Sage 与自动策略回归 48 项通过；主目录同组及 ARM 兼容回归 72 项通过。diff 空白检查通过。完整用户堆栈与当前依赖 `sageattention/core.py:158` 的 SM75 分支吻合。
- 分支与提交：`fix/h3-sm75-sage-compat`，基线 `756a185f`。隔离目录 `.tmp/h3-sm75-361`；主目录已有大量无关改动，保留原样。修复在本分支独立提交，不把主目录原有 ARM 修改带入该提交。
- 阻塞：无 RTX 2080 Ti 真机，不能宣称该卡完整视频生成已通过。当天 GitHub 同步标记为 2026-11-29，本轮仅本地提交。

## 原因与方案

用户任务 `66b907ab-6115-4832-a75f-242987a3ad9b` 在 `SamplerCustomAdvanced` 报 `RuntimeError: PassManager::run failed`。堆栈由 KJNodes 的 `sage_attention=auto` 进入 `sageattn_qk_int8_pv_fp16_triton`，最后在 Triton 的 `make_ttgir` 阶段失败。

当前发布依赖针对 SM75 自动使用 Triton 实现。22GB 显存扩容不会改变 2080 Ti 的 SM75 架构。针对该架构选择已有标准 Attention：Sage 转 standard，Turbo+Sage 转 Turbo，保留原有步数、分辨率、LoRA 与用户保存的偏好。现代显卡继续使用原有 Sage 路径，不改依赖版本或已发布资源。

## 验收

- 模拟 SM75 并验证默认设置、环境变量、显式工作流和节点检查均选择实际兼容模式；Turbo 仍保留。
- SM80/86/89/90/120/121 与未知设备的原有行为保持不变。
- 自动策略报告真实有效模式。
- 针对本次改动运行回归并检查差异，主工作区只应用与既有 ARM 兼容代码相容的对应修改。
- 用户临时处理：设置中的加速方案选择「标准 Attention」，重新提交任务；若使用 Turbo+Sage，可选择 Turbo 8-step。

## 实现与验证记录

- `app/h3_memory.py` 读取并缓存执行主机的 compute capability，对当前运行时的 SM75 使用标准注意力。
- `app/config.py` 统一设置及环境变量的有效模式；`app/h3_workflow.py` 对显式参数也应用相同选择；`app/comfy_client.py` 节点检查使用有效模式；`app/h3_auto_acceleration.py` 如实报告 effective_mode。
- `tests/test_h3_sm75_attention.py` 覆盖 SM75、现代显卡、配置不回写、Turbo/规格保留及节点需求。没有修改已发布依赖、正式版本或正在运行的服务。
- 隔离分支：`.venv/Scripts/python.exe -m pytest tests/test_h3_sm75_attention.py tests/test_sage_attention.py tests/test_h3_auto_acceleration.py -q` → 48 passed。
- 主目录：以上命令追加 `tests/test_arm_compat.py` → 72 passed。主目录只对既有 sage_attention_supported 加入 SM75 分支，并同步专项测试和这两份文档。
- 没有远程访问或改动报错用户的电脑；安装包未构建、未发布、未推送 GitHub，需后续累计发布才能交付自动适配给现有安装。
