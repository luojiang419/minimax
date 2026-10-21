# 上游与固定版本

- 来源：https://github.com/exportAnything/ComfyUI-FastH3-VSA
- 固定提交：`c1798183d89f7143d021c16507e4bb7ac0b3decc`
- 使用上游 `nodes.py`、`vsa.py`、`__init__.py` 和两文件 gate loader 补丁；许可证见 `LICENSE`、`NOTICE`。
- 配套模型：https://huggingface.co/FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree
- 本项目使用 Kijai INT8 ConvRot 权重，完整大小和 SHA-256 固定在 `scripts/h3-vsa-models.json`。
- Windows Python 3.12、ComfyUI 0.33.4 加载补丁、官方 Comfy Kitchen 0.2.39；依赖完整快照同时保留图片兼容支持。
- 固定四步 `simple` + `res_multistep`、10% video block 保留；`failure_mode=error`，禁止静默 dense fallback。

本项目未获取“万能君的软件库”软件源码；此处实现其 V1.7 公开说明中的 VSA/FastH3 技术路径，不声称私有实现或测试环境完全相同。
