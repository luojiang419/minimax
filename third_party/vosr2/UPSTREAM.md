# VOSR 2.0 独立推理来源

- 官方模型与算法：<https://github.com/cswry/VOSR>，Apache-2.0。
- 本目录源于官方 README 推荐的社区实现 <https://github.com/ylchen333/ComfyUI-VOSR2>，固定提交 `6a21810b3f4f1a0ffc477c55330db0ac03c671f0`，Apache-2.0，完整许可见 `LICENSE`。
- 保留模型文件头中的 DINOv2、EVA、LightningDiT 等上游归属说明。
- 本地修改：ComfyUI ops 改为标准 `torch.nn`；使用 meta 构造、严格权重加载及组件 CPU 卸载；移除节点注册、torch.hub、Hugging Face 自动下载和 ComfyUI 进度条。
- DINOv2 使用经固定 SHA-256 校验的官方 `.pth`，只以 `weights_only=True, mmap=True` 读取，不额外转换为重复权重。
- 模型在 `scripts/vosr2-models.json` 中独立列出，不随轻量升级包分发。torch、numpy、OpenCV、einops、safetensors 复用现有魔塔辅助依赖快照；不安装官方 requirements.txt 中的训练组件。
- VOSR 2.0 是单步图像生成式超分。工作台视频适配逐帧固定 seed、分块处理，没有多帧时序建模。
- 高显存适配：按空闲显存启用子模型GPU驻留、GPU颜色对齐与量化，保留DINO/DiT及VAE的批处理接口。自动模式使用实机验证过的单块顺序；大批量在当前样本上未提升稳态速度，并增加局部像素差异。保留512px分块、64px重叠、原始噪声及融合顺序；小显存仍逐块/卸载，OOM可缩批并退回组件卸载。未新增依赖或改变模型权重。
