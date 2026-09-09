# NVFP4 在 Ada 显卡会回退模拟算子

## 问题表现

NVFP4 文本编码器文件可以在 RTX 40 系显卡上被 ComfyUI 发现和加载，但不能据此判断获得了 NVFP4 原生加速。上游模型卡只在 Blackwell `sm_120` 实测，并注明 NVFP4 需要硬件支持。

## 触发条件

- GPU 为 Ada，例如 RTX 4070 Ti SUPER，compute capability `8.9`。
- 模型使用 `TensorCoreNVFP4Layout`。
- ComfyUI 运行时支持 mixed precision quant，但 GPU 不满足 NVFP4 原生计算要求。

## 根本原因

当前 ComfyUI 的 `supports_nvfp4_compute()` 要求 NVIDIA compute capability major >= 10。Ada `sm_89` 不满足，因此 `pick_operations()` 将 NVFP4 加入 `emulated ops`，逐层反量化执行，而不是调用 Blackwell 原生 NVFP4 Tensor Core 路径。

## 无效尝试

- 只检查模型是否出现在 `CLIPLoader` 列表：只能证明文件发现成功。
- 只构造 `CLIP` 对象：权重采用惰性加载，不能证明 conditioning 计算成功。
- 根据仓库标题“L4 workflow”推断 Ada 原生支持：目标仓库未提供可信的 L4 实测证据。

## 正确解决方案

- 在 Ada 上默认使用已验证的 INT8 ConvRot 编码器。
- 将 Heretic NVFP4 标为实验方案，保持显式选择。
- 使用 `--lowvram` 和系统内存 offload。
- 验证时至少执行一次 `clip.tokenize()` + `clip.encode_from_tokens_scheduled()`，不能停在文件发现或对象构造。

## 验证方法

本机 RTX 4070 Ti SUPER / PyTorch 2.11.0 cu128：

- Heretic 文件大小与 SHA-256 通过。
- ComfyUI `text_encoders` 文件发现通过。
- `CLIPLoader(type=minimax)` 构造通过。
- 中性短文本 conditioning 编码成功，耗时 27.23 秒。
- 未加载 diffusion/VAE，未执行视频生成。

## 如何避免

量化模型的“文件可加载”“算子可执行”和“硬件原生加速”是三件事。部署新格式时必须同时检查 GPU compute capability、ComfyUI backend 选择和最小真实计算。

## 影响模块

- `app/h3_workflow.py`
- `vendor/ComfyUI/comfy/ops.py`
- `vendor/ComfyUI/comfy/model_management.py`
