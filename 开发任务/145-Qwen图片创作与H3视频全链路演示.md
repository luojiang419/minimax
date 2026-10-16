[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen 图片创作与 H3 视频全链路演示

状态：演示及追加的原 H3 后端加载验证均完成。原 H3 0.33.4 无法直接加载 Qwen 2.1 主模型和 VAE；隔离的 0.37.0 共用后端已完成图片与视频实测。
下一步：正式集成应采用兼容 Qwen 2.1 的公共后端，完成其他 H3 模式回归，再按项目依赖发布流程打包；不能只增加模型路径或 GGUF 节点。
TODO：本次演示和加载验证无未完成项；正式升级发布仍不属于本次范围。
最近验证：26 个 Python 用例、6 个 Node 素材/引用回归通过；Ruff 及 JS 语法通过。真实文生图、参考图编辑、图片转 H3 视频均完成，首帧像素一致，视频为 H.264/AAC、512×512、24 FPS、56 帧（2.333 秒）。
追加验证：2026-10-16 原 vendor/ComfyUI 0.33.4 + H3 Python（PyTorch 2.11.0+cu128）的实际 API 提交与逐组件 CPU 加载测试完成，结果见文末。
Branch/Commit：`feat/qwen-image-creation`，功能提交 `86df8a6`；本文件完成状态由后续文档提交记录。
GitHub：2026-10-16 同步标记已存在，本次仅本地提交，不推送。
阻塞：无；当前是本机演示，不构建或发布正式升级包。

## 目标与边界

基于 `G:/app/qwen2.1` 的真实 Qwen Image 2.1 GGUF 工作流，为 H3 工作台添加图片创作页面，支持文生图、参考图编辑、异步任务、图库和 OpenAI 兼容生成接口。生成后明确点击进入视频页面，携带所选图片作为首帧；跳转不自动提交视频任务。

图片与视频共用 ComfyUI 地址及 H3 现有 GPU 锁，避免独立推理进程争抢显存。演示环境可复用相邻 Qwen 项目的模型和 Python，采用隔离的兼容后端目录，不覆盖两个项目已有运行时、图库和账号库。原 H3 依赖补齐、升级清单和正式发布流程保持有效。本次不发布安装包，不递增正式版本。

## 验收

- 图片创作页可实际生成并展示 PNG，支持上传参考图、查询任务和刷新恢复。
- 同一 ComfyUI 实际先生成图片，再以该图片完成一条 H3 短视频；记录两个 prompt ID 与端口。
- 浏览器与桌面入口的首帧交接正确，原提示词与素材不会被静默覆盖。
- 参数错误、缺模型或节点、任务失败和服务重启有明确反馈，不伪造进度。
- 新接口验证、受影响回归检查和浏览器截图通过；仅提交本任务文件，保护已有 126 文档及未跟踪配置数据。

## 运行入口

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_image_studio_demo.ps1
# 可选：-QwenRoot <Qwen项目目录> -WebPort 7871 -ComfyPort 8190 -WorkbenchPort 7872 -NoBrowser
.venv/Scripts/python.exe scripts/stop_image_studio_demo.py
```

- `http://127.0.0.1:7872/`：使用真实桌面前端的一体化浏览器演示。底部增加“图片创作”，点击结果的“用作视频首帧”切到原视频工作台。系统设置、更新等原生操作仍需桌面程序；演示不伪造生成结果或进度。
- `http://127.0.0.1:7871/image-studio/`：独立图片创作页。
- `http://127.0.0.1:7871/`：原 H3 Web 表单，支持 `?image_id=<ID>` 带入图片。
- `http://127.0.0.1:7871/docs`：实际 API 定义。
- `http://127.0.0.1:8190/`：两种生成共用的唯一演示 ComfyUI。

`prepare_image_studio_demo.py` 只复制 Qwen ComfyUI 源码和所需插件到 `.tmp/image-studio-demo/ComfyUI`，通过额外模型路径读取两项目现有权重。模型、Qwen 账号库与图库不复制、不覆盖。Qwen API 服务也不启动，不占用原项目的 8122/8192/8193。

演示图片、任务数据库及运行日志在 `.tmp/image-studio-demo/`，视频仍通过 H3 原有作品库保存到 `outputs/web/`。演示复用原有 H3 历史，不删除已有作品。停止脚本先核对记录 PID、入口脚本和工作目录，再结束演示进程树；不会按端口停止原工作台。

## 图片节点与 API

`app/image_studio.py` 持有与 `JobManager` 相同的 `ComfyClient`，使用同一个 `outputs/runtime/clone-gpu.lock`；图片、视频、克隆任务不会在本项目内同时抢占 GPU。图片任务和图库用 SQLite 持久化，服务重启后将中断任务标记为失败，保留已生成图片。事件可用时报告真实编码、采样和保存阶段，事件断开时不推算百分比。

`app/qwen_workflow.py` 移植真实 Qwen 工作流与参考图预处理：GGUF、INT8 编码器、BF16 VAE、CPU 无损 KV 缓存；首参考完整画幅；原生 2K 预算，4K 从 2K 放大并标明 `sampling_size` / `native_resolution`。

| 接口 | 行为 |
| --- | --- |
| `GET /api/image-studio/status` | 核对当前共用后端实际节点与三份权重，返回缺项及真实后端 URL |
| `POST /api/image-studio/jobs` | 异步提交，支持 prompt、model、size、quality、steps、seed、n、image |
| `GET /api/image-studio/jobs`、`GET /api/image-studio/jobs/{id}` | 最近任务与单任务状态、逐张结果、真实 prompt ID |
| `GET /api/image-studio/images`、`GET /api/image-studio/images/{id}` | 最近 100 张图片和元数据 |
| `GET /api/image-studio/images/{id}/file` | PNG 文件，同源预览、下载及视频首帧交接 |
| `GET /v1/models` | 本地 Qwen 模型 |
| `POST /v1/images/generations` | OpenAI 兼容同步图片生成，支持 URL/base64 输出及 data URL 参考图 |
| `POST /v1/images/edits` | multipart 多参考图编辑，支持重复 image 字段 |

图片 API 示例（7871/7872 均转入同一个节点）：

```json
{"prompt":"窗边的一只橘猫，柔和自然光","size":"1024x1024","steps":12,"n":1}
```

演示支持每次 1～8 张结果、最多 16 张参考图，单图 20MB；`seed` API 使用整数，页面限制为 JavaScript 可精确表示的安全整数。蒙版合成、BiRefNet 透明输出、原 Qwen 账号管理与助手配置未纳入本次演示；蒙版编辑明确返回 422。

## 实机验收记录（2026-10-16）

共用后端均为 `127.0.0.1:8190`，没有启动第二个图片推理进程。

- 文生图任务 `d103b7047f9240cb8c7a7da4a41b8a5d`，Comfy prompt `02541f89-d656-48e6-96e6-aea7febc8c4b`：1024×1024、12 步，后端约 74.43 秒；图片 ID `51e526f623c84ff5a3bdc74b2e4e69d2`。
- 页面按钮带入首帧后，H3 任务 `5b84cf57-c3a4-41bd-b3d2-61d5401618ef`，Comfy prompt `fe1f2982-2d65-49f8-a46b-f6b128360eef`：Square 512×512、请求 2 秒、8 步，任务约 197.34 秒；H3 帧网格使实际成片为 56 帧 / 2.333 秒。
- 成片 `outputs/web/本地H3-285-LWai-20261016-232455.mp4`，FFprobe 确认 H.264/AAC、24 FPS。抽帧可见同一只橘猫在原咖啡馆窗边连续转头。
- 源 PNG 与 H3 归档首帧 `h3_refs/first_0d79b71cc3f34efa99184504954d9636.png` 的 RGB 尺寸及像素完全一致。
- 在内嵌图片页点击“继续编辑”，保持猫与构图、改成晨光：任务 `2f635484a7854f1695f2f24e966403c4`，prompt `b5f9f371-3751-42f6-a90e-3c291fc48c61`，512×512、8 步，后端约 72.58 秒；结果 ID `d53383142d1144ca8ee309421d89add9`。
- `verification.json`、`video-verification.json`、`video-frames.png` 和运行日志保存在 `.tmp/image-studio-demo/`。
- 浏览器实际验证独立页、工作台内嵌页、首帧交接、参考图继续编辑、真实进度和结果；内嵌布局在当前 1280×720 视口下可直接看到视频交接按钮。

## 正式集成边界

现有 H3 正式 ComfyUI 0.33.4 缺 Qwen 2.1 支持。演示验证了以 Qwen 0.37.0 为底座加载 H3 插件的首帧生成路径，不表示所有 Ref2VA、克隆、Turbo/Sage/NSFW 组合均完成新后端回归。0.37.0 下 H3 插件的实验 embedding-memory 优化会主动降级为后端默认生命周期；本次首帧任务实际成功。

正式发布前必须把选定的公共后端、GGUF 节点与兼容依赖纳入新的完整依赖版本，上传魔塔并通过既定构建/发布校验；不能以本机相邻项目路径或本次演示暂存目录作为升级包依赖。当前 `scripts/h3-dependencies.json` 及自动补齐入口保持不变，本次不递增 0.4.126，不发布魔塔安装包。

## 启动恢复验证

停止脚本实际停止了本次演示的三个服务，随后启动脚本重新组装并启动成功；原 7860 监听 PID `173984` 前后相同。API 回读确认两条图片任务仍为 `completed`，视频任务仍为 `done` 且文件可用；共用后端 `8190` 的依赖检查通过。最终代码已重新载入 API，透明背景请求明确返回 422。浏览器重新加载后恢复两张图片、生成参数及正常连接状态。最终截图：`.tmp/image-studio-demo/workbench-preview.png`。

## 追加：原 H3 后端直接加载验证

2026-10-16 按用户要求，直接使用 `vendor/ComfyUI/main.py`（0.33.4）与 H3 的 `.venv/Scripts/python.exe`，在临时端口 8191 启动 CPU 验证实例。只通过额外模型路径引用 Qwen 原模型，输入、输出、用户目录和日志置于 `.tmp/qwen-on-h3-validation/`，未替换原后端源码或安装 Python 包。

原样提交真实 Qwen 512×512、4 步最小工作流，HTTP 400：`missing_node_type`，首先报告 `UnetLoaderGGUF` 不存在。实际节点目录还缺少 `TextEncodeQwenImage21`、`QwenImage21Cache`；H3 的 `MiniMaxH3ImageToVideo` 节点存在。编码器和 VAE 文件名可枚举，不代表其架构已受支持。

为排除“只是缺 GGUF 插件”，另启独立 CPU 进程：从原 Qwen 项目临时导入 GGUF 节点，gguf Python 包仅复制到测试专用目录；明确断言 `comfy.sd` 来自 H3 的 `vendor/ComfyUI`，不加载 Qwen 的 Comfy 核心，然后实际读取三份权重：

| 组件 | 实际结果 |
| --- | --- |
| 主模型 `qwen-image-2.1-UC-Q6_K.gguf` | 加载失败：`ERROR: Could not detect model type`；原核心没有 `QwenImage21` 架构类 |
| 编码器 `qwen3vl_8b_int8_convrot.safetensors` | 可构造 `Qwen3VLTEModel_` 并完成 tokenize，但使用的是通用 `Qwen3VLTokenizer_`，不是已验证的 Qwen Image 2.1 专用编码路径；本项不能作为生图兼容结论 |
| VAE `qwen_image_2.1_vae_bf16.safetensors` | 加载失败，误入旧 `WanVAE` 构造，出现大量 `size mismatch`；例如实际 `encoder.conv1.weight` 为 `[96,4,1,3,3]`，旧实现期望 `[160,12,3,3,3]` |

结论：当前原 H3 后端不能直接运行 Qwen Image 2.1，问题包括主模型架构、VAE 实现及工作流节点；复制模型、符号链接或单独补 GGUF 均不足。没有进入原后端的 GPU 采样阶段，不声称完成原版生图。此前成功的图片和视频来自隔离的 0.37.0 公共后端，两者需明确区分。

证据：`.tmp/qwen-on-h3-validation/native-api-report.json`、`load-report.json`、`load_models.py`、`native-server.log`、`load-out.log`、`load-error.log`。临时 8191 验证实例已停止；原 7860 工作台及 7871/7872/8190 演示服务继续运行。
