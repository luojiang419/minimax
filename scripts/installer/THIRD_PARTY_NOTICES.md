# 第三方组件与模型来源

本离线包保留 ComfyUI、custom_nodes、Python、FFmpeg 及各 Python 包自带的许可文件和源码。依赖版本见 runtime/requirements-lock.txt；源码版本见 runtime/source-revisions.json。

- ComfyUI：vendor/ComfyUI/LICENSE（GPL-3.0），源码 https://github.com/Comfy-Org/ComfyUI
- KJNodes：vendor/ComfyUI/custom_nodes/ComfyUI-KJNodes，源码 https://github.com/kijai/ComfyUI-KJNodes
- Python：runtime/python/LICENSE.txt，https://www.python.org/
- FFmpeg：runtime/ffmpeg/LICENSE，构建来源 https://www.gyan.dev/ffmpeg/builds/ ，源码 https://ffmpeg.org/download.html
- PyTorch、Triton、SageAttention 等：runtime/python/Lib/site-packages 中对应 dist-info/licenses 或 LICENSE；版本以锁定清单为准。
- Microsoft VC++ Redistributable / WebView2：由 Microsoft 官方离线安装程序安装，适用 Microsoft 对应许可条款。

模型上游（各模型适用各自许可与使用条件，不因集成而改变）：

- 基础 H3 编码器、扩散模型和 VAE：https://huggingface.co/Comfy-Org/MiniMax-H3
- Turbo：https://huggingface.co/lightx2v/Minimax-h3-Turbo
- AfterMidnight：https://huggingface.co/SexGod1979/AfterMidnight-MiniMax-H3-NSFW
- NaughtyTimes：https://huggingface.co/SexGod1979/NaughtyTimes-MiniMax-H3
- Heretic：https://huggingface.co/sakamakismile/Qwen3-VL-32B-Heretic-MiniMax-H3-NVFP4

上游模型说明与许可证副本放在 model-notices/。此文件是来源索引，不替代上游完整许可。
