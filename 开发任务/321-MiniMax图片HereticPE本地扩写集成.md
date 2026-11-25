# MiniMax 图片 Heretic PE 本地扩写集成

[CODEX_LONG_TASK_CONTINUE_V3]

- 按用户要求结束 27B Heretic PE 的集成。文生图、多参考出图样片和历史实现留在本分支。
- 已在本机比较 Qwen3.5‑9B Heretic v2 与 Qwen3‑VL 4B 的中文扩写。此次验证覆盖提示词与参考图编号，后续集成需要新的任务范围。
- 最近通过真实图片创作接口分别完成文生图与双参考图的 2048 × 2048 出图。30 项本轮定向回归通过。Qwen 初始化用例在 0.4.192 基线同样失败。
- Git 分支为 `feat/minimax-image-heretic-pe-integration`，最后一项功能实现为 `3eb1f905`。基线为 `0bcc998d`，当日同步已检查。

## 轻量模型扩写试测

- 使用同一条中文人物提示词和同一组建筑双参考输入，只测扩写。在 RTX 4070 Ti SUPER 上，Qwen3.5‑9B Heretic v2 Q4_K_M 关闭思考后，加载 44.55 秒，人物 8.42 秒，建筑 3.55 秒。显存采样约 8.3–8.4 GB。保留了指定的装束、光向、书店层数、红砖和深绿雨棚，以及两张参考图的编号和用途。试测凭据在 `outputs/qwen35-9b-heretic-expansion/`。
- 同一组输入下 Qwen3‑VL 4B 加载 12.19 秒，人物 2.20 秒，建筑 4.38 秒，显存采样约 6.1–6.2 GB。两份输出也保留了主要要求，现有试测只覆盖各一次。试测凭据在 `outputs/qwen3-vl-4b-expansion/`。
- 9B 用本地模型库中的 `tpnlabs` 主权重，另补作者同版本的 F16 视觉组件并验证了 SHA-256。9B 和 4B 均在本地独立 llama.cpp 实例运行。

## 发布复核

- 对照用户魔塔仓库的 829 个文件、上游作者的魔塔账号和公开模型索引，未找到该文件名与 SHA-256 对应的权重。MiniMax 官方魔塔 PE 是不同权重。
- 现有公开安装包使用匿名魔塔下载。未找到能为该匿名资源限制接收方地区的方式。本地验证使用固定上游下载源和同版本 LICENSE、NOTICE。

## 本地 GPU 验收

- 普通创作接口复验使用实际工作流解析、模型路径登记和 ComfyUI。文生图扩写 289.031 秒，双参考图扩写 317.344 秒。双参考成片采用了第一张图的蓝色花瓶轮廓和第二张图的橙色布景。成片、两张参考图和任务记录位于 `outputs/heretic-pe321/`。

- 权重位于 `.tmp/heretic-pe-next/model-check/`，17,916,218,947 字节，完整 SHA-256 与本任务固定值一致。
- 独立 ComfyUI 使用已安装的发布依赖覆盖层和 RTX 4070 Ti SUPER。图片任务执行器实际读取扩写正文，等待后端释放 PE 权重，再用原生 MiniMax Image 模型完成六步采样。模型路径和依赖安装入口由隔离验收脚本注入，实际推理、显存清理和成片保存均通过真实后端。
- 原图及任务记录位于 `outputs/heretic-pe321/`。PNG SHA-256 为 `14abe4b9cee08eb5477d054087d8b8efe912e2690ae8a36fad64145d2dbf5706`。原始后端和验收脚本位于 `.tmp/heretic-pe-next/`。
- 用户确认独立工作流授权继续暂缓，Linux 0.1.22 后续单独验证发布。

## 接入约定

仓库 https://huggingface.co/tuanlai001/H3-IMAGE-PE-HERETIC-NVFP4-COMFYUI 提供提示词扩写模型，不能替代 MiniMax 生图主模型或 H3 条件编码器。固定来源提交 `5d575fc74108abb24598f5fd359cc051a57f9a72`，权重 `minimax-h3-image-pe-t2i-abliterated-nvfp4.safetensors`，17,916,218,947 字节，SHA256 `6681cfa840a23c2371a2ef3e3cc81d77e2f285444e9a7d572451da798f48e57a`。

MiniMax Image 的本地扩写默认启用，支持文生图和最多 16 张普通参考图。PE 通过 CLIPLoader 和 TextGenerate 扩写提示词。多参考模式按上传顺序提供缩略图并校验显式引用编号，原版参考图进入下游 MiniMax Image。扩写结果保留在任务记录，完成显存交接后运行 W4A8 六步 CFG1 生图。权重独立按需下载。

验收覆盖资源固定哈希、缺件下载、工作流路由、参考图顺序、扩写输出检查、取消与失败传播以及原工作流回归。本机以真实 PE 权重分别验证文生图和两张参考图。
