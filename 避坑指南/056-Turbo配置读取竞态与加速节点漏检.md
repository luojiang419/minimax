# Turbo 配置读取竞态与加速节点漏检

## 问题表现

选择 Turbo 后，如果配置读取失败却回退默认模式，实际提交的工作流可能不含 LoRA。只有 steps=8 的历史记录无法区分普通低步数与 Turbo。

## 触发条件与根因

- 控制面板直接 fs::write 共享配置文件，写入过程存在文件已截断但 JSON 尚未完整的窗口。
- Python 捕获读文件/JSON 错误后直接返回默认 SageAttention，导致静默换模式。
- 必需节点列表在计算 missing 之后才追加 LoRA/Sage，因此两种加速节点没有真正参与检查。
- 执行层由实际图反推模式，图中 LoRA 丢失时无法知道最初选择的是 Turbo。

## 正确解决方案

- 同目录临时文件写完、sync 后 rename 替换，保存成功后再更新控制面板内存状态。
- 读取瞬态错误短暂重试；持续错误明确阻止提交，不回退为另一个模式。
- 收集完整 required 后再计算 missing；从实际 ComfyUI object_info 的模型列表确认 LoRA 可选。
- 持久化提交时 acceleration_mode，执行时校验 LoRA 实际连接到采样主模型、文件名/强度、8 步计划。
- 控制面板持续显示服务实际生效状态；环境变量覆盖不能显示成已生效。

## 验证方法

tests/test_sage_attention.py 模拟截断写入；tests/test_turbo_auto_loading.py 模拟缺失/旁路/零强度/错误文件和排队后切换；Rust 并发读取测试确认 JSON 始终完整。

核对真实任务 API 的 acceleration_mode、ComfyUI queue/history 的模型链路，以及 MiniMaxH3 主模型的补丁日志。VAE 或文本编码器的 0 patches 不代表主模型未挂载 LoRA。

## 影响模块与边界

控制面板配置保存、app/config.py、app/comfy_client.py、app/jobs.py、任务持久化。此问题与分辨率过高导致 OOM 是两类问题；不能据此推断所有历史失败都源自未挂载 LoRA。
