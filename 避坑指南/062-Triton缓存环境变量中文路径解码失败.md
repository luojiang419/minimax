# Triton 缓存环境变量中文路径解码失败

## 问题表现

Windows 下 SageAttention 开始采样时，在 triton.knobs.getenv 读取 TRITON_CACHE_DIR 时抛出 UnicodeDecodeError。安装路径含中文本身不是此次错误的原因。

## 根本原因

验收脚本将含中文的输出目录直接设为 TRITON_CACHE_DIR。当前 Triton Windows 原生 getenv 返回的本地编码字节被按 UTF-8 解码，导致失败。这是验收配置引入的问题，安装版启动代码并未设置该变量。

## 解决方法

使用默认缓存目录，或为测试指定纯 ASCII 缓存目录。verify_generation.py 提供 --triton-cache-dir 并校验 ASCII；不再将测试视频目录作为缓存环境变量。

## 验证

2026-09-13，用安装包的独立 Python、中文安装路径和 ASCII 缓存目录，SageAttention 多参考生成及 Turbo+SageAttention 生成完成，MP4 全帧解码通过。

## 相关测试注意事项

- 分辨率应使用 /api/config 返回的真实名称，例如 Square 512x512，不能自行拼接名称。
- 读取 FFmpeg 输出时显式指定 UTF-8，避免 Windows 默认 GBK 解码工具输出失败。
- 这些是测试工具配置问题，不应据此修改无关的模型或生产工作流。
