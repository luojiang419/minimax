# 第三方组件与模型来源

H3 显存优化插件来自 https://github.com/Zironic/H3-Optimizations ，固定提交 `2c5b1a1176d9ad0e39f5112b7246b7c5ba2254b0`。插件、原生内核源码及其许可和来源随魔塔 `h3-deps/20261016-1/` 节点包提供。需要兼容旧后端时，按清单安装 ComfyUI 0.33.4 源码（GPL-3.0）及 comfy-kitchen、comfy-aimdo、blake3、simpleeval 的独立 Python 依赖；保留发行版许可证与元数据，不含模型、用户数据或 PyTorch。版本和逐文件 SHA-256 见 `scripts/h3-dependencies.json`。

克隆结构控制节点：ComfyUI-H3-FunControl，https://github.com/wyzborrero/ComfyUI-H3-FunControl ，Apache-2.0；固定源码与本地修改说明位于 third_party/h3-fun-control。控制权重来源：https://huggingface.co/Kijai/MiniMax-H3-experimental ，原始模型：https://huggingface.co/alibaba-pai/MiniMax-H3-Fun-Controlnet-Union ，适用 MiniMax-H3 Community License。权重校验值见 app/clone_control_runtime.py。

本离线包保留 ComfyUI、custom_nodes、Python、FFmpeg 及各 Python 包自带的许可文件和源码。依赖版本见 runtime/requirements-lock.txt；源码版本见 runtime/source-revisions.json。

- ComfyUI：vendor/ComfyUI/LICENSE（GPL-3.0），源码 https://github.com/Comfy-Org/ComfyUI
- KJNodes：vendor/ComfyUI/custom_nodes/ComfyUI-KJNodes，源码 https://github.com/kijai/ComfyUI-KJNodes
- Python：runtime/python/LICENSE.txt，https://www.python.org/
- DLSS 5 客户端来自 https://github.com/Blueforcer/ComfyUI-DLSS5-Enhancer 的 `796ed5927a202ba50b5c929cd08e16b365041162` 提交，MIT 许可见 `app/dlss5_vendor/LICENSE`。原生运行时由 `scripts/install_dlss5_runtime.py` 从上游 v3.0 发布页单独安装。
- FFmpeg：runtime/ffmpeg/LICENSE，构建来源 https://www.gyan.dev/ffmpeg/builds/ ，源码 https://ffmpeg.org/download.html
- DLSS 5 客户端：Blueforcer/ComfyUI-DLSS5-Enhancer 固定提交 `796ed5927a202ba50b5c929cd08e16b365041162`，MIT，原文见 `app/dlss5_vendor/LICENSE`。首次使用时根据 `scripts/dlss5-runtime.json` 获取和校验 v3.0 原生组件，适用各组件条款。上游说明见 https://github.com/Merserk/dlss5-visual-enhancer/tree/v3.0#license-and-third-party-notices
- PyTorch、Triton、SageAttention 等：runtime/python/Lib/site-packages 中对应 dist-info/licenses 或 LICENSE；版本以锁定清单为准。
- Microsoft VC++ Redistributable / WebView2：由 Microsoft 官方离线安装程序安装，适用 Microsoft 对应许可条款。

模型上游（各模型适用各自许可与使用条件，不因集成而改变）：

- 基础 H3 编码器、扩散模型和 VAE：https://huggingface.co/Comfy-Org/MiniMax-H3
- Turbo：https://huggingface.co/lightx2v/Minimax-h3-Turbo
- AfterMidnight：https://huggingface.co/SexGod1979/AfterMidnight-MiniMax-H3-NSFW
- NaughtyTimes：https://huggingface.co/SexGod1979/NaughtyTimes-MiniMax-H3
- Heretic：https://huggingface.co/sakamakismile/Qwen3-VL-32B-Heretic-MiniMax-H3-NVFP4

上游模型说明与许可证副本放在 model-notices/。此文件是来源索引，不替代上游完整许可。

可选视频深度高质量档：Video Depth Anything Base（CC-BY-NC-4.0，仅限非商业用途），权重不作修改。模型来自 https://modelscope.cn/models/depth-anything/Video-Depth-Anything-Base ，独立运行时来自 https://modelscope.cn/models/jiangjiang419/shiyin-video-depth-runtime 。运行时依赖按原许可证分发，清单和SHA-256位于scripts/clone-depth-runtime.json；当前worker复用冻结依赖，不使用包内旧版CLI。

克隆中心新增来源：Video Depth Anything Small（Apache-2.0，源码与许可证位于third_party/video-depth-anything）、OpenCV Zoo PPHumanSeg、Qwen3-VL-4B-Instruct Q4（https://modelscope.cn/models/Qwen/Qwen3-VL-4B-Instruct-GGUF）、llama.cpp b11100（上游 https://github.com/ggml-org/llama.cpp ）、Real-ESRGAN x2plus（上游 https://github.com/xinntao/Real-ESRGAN ）。llama.cpp Windows 包和 Real-ESRGAN 权重经 SHA-256 核对后镜像于 https://modelscope.cn/models/jiangjiang419/minimaxh3/tree/master/clone-deps ；H3 Ref2VA 与结构控制权重使用 https://modelscope.cn/models/Comfy-Org/MiniMax-H3 。清单和校验值位于 scripts/clone-models.json 及 app/clone_control_runtime.py。

克隆中心人物遮罩 quality 档使用 [BiRefNet](https://huggingface.co/ZhengPeng7/BiRefNet)（MIT）。首次使用时优先从魔塔下载模型权重及必需的模型定义文件，逐项按 scripts/clone-models.json 的 SHA-256 校验；这些文件不进入源码仓库。人物分割档位独立于 Video Depth Anything 的 Small/Base 深度档位。

quality 分割所需 Python 依赖由魔塔的版本化压缩包按需补齐，包内保留各发行版的许可证文件及元数据。压缩包的 SHA-256 和版本见 scripts/clone-models.json；安装目录位于用户可写的 outputs/runtime/clone-quality-pydeps。

指定演员视频跟踪使用 [Meta SAM 2](https://github.com/facebookresearch/sam2) 的 SAM 2.1 Tiny 官方源码与检查点，源码、模型和检查点采用 Apache-2.0。首次使用时从固定官方提交与 Meta 官方权重地址下载并按 scripts/clone-models.json 的大小和 SHA-256 校验；只提取运行所需的 `sam2/` 模块，安装目录位于用户可写的 outputs/runtime/clone-tracking-python。Apache-2.0 全文见 model-notices/Apache-2.0.txt。

图片创作透明背景同样使用 BiRefNet（MIT），许可证随安装包保留于 third_party/birefnet/LICENSE。模型的固定魔塔 revision、大小及 SHA-256 见 scripts/qwen21-background-model.json。完整非 extra Python 依赖快照见 scripts/qwen21-background-dependencies.json，首次使用自动补齐到 outputs/runtime/image-background-python；独立 CPU 进程加载，不替换工作台配套的 PyTorch / torchvision 或 H3 的 CUDA。各 Python 发行版的许可证和元数据随魔塔独立依赖包保留。

收藏工作流集成来源：

- Moody Krea2 Prompt Writing Skill：catlover1937 / noway163，版本3374087；原始文件及 SHA-256 见 app/workflow_resources/manifest.json，来源 https://civitai.red/models/2976901 。
- Moody MiniMax H3 Prompt Writing Skill：catlover1937，版本3416529；来源 https://civitai.red/models/3010554 。
- Moody Moss Prompt Writing Skill：catlover1937，版本3415969（V4 文件保留原始内部标题），来源 https://civitai.red/models/3010146 。
- Moody 原始工作流完整文件保存在 app/workflow_resources/originals；作者、版本、原文件名和 SHA-256 由同目录清单记录。适配只改变任务输入绑定、前端虚拟连线、输出节点和本机兼容的执行精度/注意力实现。
- Swarm Wildcards / Heel Wildcards：来源版本1804779 / 3309330；按原文件保存词条并逐文件校验，仅在用户明确输入通配词时展开。
- MOSS 原生后端：Comfy-Org/ComfyUI，固定提交6d352802d8f8b9133f664a1757d6c6d26390c335；独立兼容包保留后端、节点及各 Python 发行版的许可证，不包含模型或完整 Python/PyTorch。MOSS 上游说明 https://github.com/OpenMOSS/MOSS-Image 。
- SeedVR2：https://github.com/numz/ComfyUI-SeedVR2_VideoUpscaler ；ClearReality Soft：https://huggingface.co/Kim2091/ClearRealityV1 。模型继续遵守各自原许可。


## Slop 示例 Director 配套节点

- DaSiWa-H3-Director：原仓库 https://github.com/darksidewalker/ComfyUI-DaSiWa-Nodes ，固定提交 `9d739d01f95667504bf0b4c9a3f010b7f24a06ac`，GPL-3.0。独立依赖包保留源文件与 LICENSE，入口仅注册 Director/Guide，原始入口保留为 UPSTREAM_INIT.py。
- KJ-H3-Memory：ComfyUI-KJNodes 的 minimax_nodes.py 原始文件，仅注册 MiniMaxLowVRAMAttention 与 MiniMaxChunkFeedForward；许可证随独立依赖包保存。
- Slop 原始 UI 图来自 Civitai 原示例视频的内嵌 workflow 元数据，仅作为资源数据；工作台用自身输入、队列、作品导出代替声音通知与全局清理。

重构视界局部编辑页面、蒙版、图层、版本、历史及配套后端来自 luojiang419/SHIYIN-AI（2026-11-26 快照）。原始文件来源与 SHA-256 记录于 app/atlas_upstream/UPSTREAM.json；原项目完整许可保留于 app/atlas_upstream/LICENSE-SHIYIN-AI 和前端 atlas/LICENSE-SHIYIN-AI。宿主适配说明见 app/atlas_upstream/README.md。SAM ViT Base（facebook/sam-vit-base）采用 Apache-2.0，固定模型 revision 为 70c1a07f894ebb5b307fd9eaaee97b9dfc16068f，首用补齐，不随轻量升级包携带。
