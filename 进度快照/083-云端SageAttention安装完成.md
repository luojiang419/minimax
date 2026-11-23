# 083 - 云端 SageAttention 安装完成

生成时间：2026-08-08

## 已完成内容

- 自动识别优云智算 ComfyUI 路径为 `/workspace/minimax-h3-comfyui/ComfyUI`，Python 为 `/workspace/minimax-h3-comfyui/myenv/bin/python`。
- 确认云端为 RTX 4090 48GB（SM89）、Python 3.12.11、PyTorch 2.13.0+cu130、Triton 3.7.1。
- 安装 ComfyUI-KJNodes，并固定实际安装提交 `60cd6bc1870db94c6eeb05fbe455147a8e91c4e9`。
- 因镜像没有 `nvcc`，采用官方 SageAttention 1.0.6 Triton 版，不改动现有 PyTorch/CUDA。
- `pip check` 无依赖冲突；SageAttention GPU 最小内核在 RTX 4090 上实测输出有限值。
- 重启 ComfyUI 和 `minimax-h3-web`，`PathchSageAttentionKJ` 已注册。
- Web 自动探测节点并启用 SageAttention，H3 动态工作流接线为 `UNETLoader → PathchSageAttentionKJ → BasicGuider`。
- 完成一次 608×352、1 秒、4 步真实 H3 生成，耗时 85.24 秒；输出为 H.264/AAC，日志明确记录 `Using sage attention mode: auto`。
- 安装前正在运行的任务在中断前完成；其余 3 条未完成任务已按原参数恢复到新队列。

## 当前模块和修改位置

- 当前模块：优云智算云端 ComfyUI 加速节点部署与验证。
- 远端新增：`/workspace/minimax-h3-comfyui/ComfyUI/custom_nodes/ComfyUI-KJNodes/`。
- 远端 Python 环境新增：`sageattention==1.0.6` 及 KJNodes requirements。
- 本地新增：本快照、`backup/v040-cloud-sageattention/变更说明.md`、避坑指南 041。
- 应用源码未修改；云端启动脚本已具备节点自动探测能力，因此安装后自动启用。

## 代码/状态前后对比

安装前：

```text
custom_nodes: 无 ComfyUI-KJNodes
sageattention: 未安装
object_info/PathchSageAttentionKJ: false
api/status: sage_attention_enabled=false, sage_attention_ready=false
BasicGuider.model -> UNETLoader
```

安装后：

```text
ComfyUI-KJNodes commit: 60cd6bc1870db94c6eeb05fbe455147a8e91c4e9
sageattention: 1.0.6 (Triton backend)
object_info/PathchSageAttentionKJ: true
api/status: sage_attention_enabled=true, sage_attention_ready=true
BasicGuider.model -> PathchSageAttentionKJ -> UNETLoader
```

## 验证命令与结果

```text
import sageattention, torch, triton: 通过
SageAttention GPU kernel: shape=(1,256,8,128), float16, finite=true
pip check: No broken requirements found
ComfyUI custom node import: 0.2 seconds，无导入错误
真实 H3 生成: done，85.2355 秒
测试视频: H.264 608x352 + AAC，1.625 秒，207754 bytes
公网 /api/status: ready=true, sage_attention_enabled=true, sage_attention_ready=true
```

## 备份与恢复

- 远端 ComfyUI 回滚点：`/workspace/minimax-h3-comfyui/backups/sageattention-20260808-134227`。
- 远端 Web/任务回滚点：`/workspace/minimax-h3-web/.rollback/083-sageattention-20260808-134227`。
- 回滚点包含安装前 custom_nodes、pip freeze、ComfyUI commit、任务参数及恢复后的任务 ID 映射。
- 本地变更说明：`backup/v040-cloud-sageattention/变更说明.md`。

## 待办清单

- [x] 安装并注册 KJNodes。
- [x] 安装兼容的 SageAttention 实现。
- [x] 重启并启用 Web 工作流加速。
- [x] 完成真实生成验证。
- [x] 恢复安装前未完成队列。
- [ ] 可选：若后续云端镜像提供匹配 CUDA 13 的 `nvcc`，可单独评估升级 SageAttention 2.2.0；升级前必须重新基准测试，不应覆盖当前稳定版本。

## 下一步

继续从 `http://117.50.191.125:7860/` 使用；当前恢复队列会依次用 SageAttention 生成。若需要判断真实加速比例，应使用同一提示词、尺寸、步数和种子分别开关 SageAttention 做 A/B 测试。

## 已知避坑和恢复说明

- `nvidia-smi` 显示 CUDA 兼容版本不代表镜像内存在 `nvcc`；没有编译器时不能源码编译 SageAttention 2.2.0 CUDA 扩展。
- KJNodes API 内部类名仍是历史拼写 `PathchSageAttentionKJ`，不能改成 `PatchSageAttentionKJ`。
- SageAttention 1.0.6 是 Triton 实现，稳定可用但理论峰值低于 2.2.0 CUDA 扩展。
- 安装需要重启 ComfyUI；本次已保存任务参数并恢复 3 条未完成任务。
