# MiniMax Image 定向兼容层

来源：Comfy-Org/ComfyUI v0.45.2（GPL-3.0），仅携带 MiniMax 图片支持所需源码。公共核心在原项目版本上合入图片相关改动，保留原有 VSA gate 完整性校验。

manifest.json 记录每个文件 SHA-256；app/minimax_image_runtime.py 在托管后端启动前校验安装，app/h3_dependencies.py 同时接受已验证的原发布文件与本应用兼容文件。此层不修改已公开依赖包。正式发布时须通过标准构建及累计能力门禁。

本机原始文件保存在 backup/v059-minimax-image-core。模型文件独立从魔搭下载，不含于本目录。
