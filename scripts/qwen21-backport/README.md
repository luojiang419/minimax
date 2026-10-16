# H3 0.33.4 的 Qwen Image 2.1 定向兼容

保留现有 H3 核心和 PyTorch 2.11、comfy-kitchen 0.2.31、comfy-aimdo 0.4.13。
新增 Qwen 2.1 的模型类、64 通道潜空间、RGBA VAE、专用 Qwen3-VL 编码与两个工作流节点。
只在识别到 Qwen 2.1 权重时进入新增分支，不替换 H3 模型、采样器、调度器、内存管理或音视频 VAE。

`core-patches.json` 包含六个已知核心文件的输入/输出 SHA-256 和行补丁。
`apply_qwen21_backport.py` 先校验全部输入及输出，再安装；未知核心立即停止。
用户安装通过完整、独立版本的魔塔依赖快照完成，不在终端运行补丁或依赖相邻项目。

模型实现移植自本机已验证的 ComfyUI 0.37.0 Qwen Image 2.1 支持，遵循 ComfyUI 的 GPL-3.0 许可证，见 `LICENSE-ComfyUI`。
Qwen 模型计算的原始参考为 diffusers（Apache-2.0），Wan VAE 保留 Alibaba 原作者标记。
为适配原核心，使用原有 PyTorch attention、RMSNorm、LayerNorm 和预取接口；仅 Qwen 使用独立的无损前缀缓存。
缓存支持 default 精度和 cpu/gpu/auto/off，不宣称支持 int8/int4 缓存。
