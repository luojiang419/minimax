# MiniMax H3 本地 Web 生成器

第三方接入见 [工作台开发者 API 文档](API文档-开发者接入.md)，包含 AI 片场搭景、镜头编排、白模渲染和 H3 成片示例。

这是一个隐藏 ComfyUI 节点界面、只提供普通 Web 表单的 MiniMax H3 本地部署。

新设备继续开发请先阅读 [新设备开发迁移](新设备开发迁移.md)，使用完整源码快照分支并按任务文档选择开发或发布基线。

## 功能

- 文本生成视频
- 点击生成时使用工作台“AI 助手”中已启用且配置完整的 API 解析需求、优化提示词；未配置或助手不可用时保留原文继续生成，不额外安装本地提示词解析模型
- 首帧参考图上传
- 尾帧参考图上传
- 多参考素材模式：参考图 0-9 张、参考视频 0-3 个、独立参考音频 0-3 个，至少提供一种
- 参考视频内音轨自动与同编号视频配对，按 `<Video N>`、`<Audio N>` 引用
- 独立参考音频支持 MP3、WAV、M4A、AAC、FLAC、OGG，按 `<Audio N>` 引用
- 生成等待计时
- Web 输出区显示六阶段生成时间线、真实采样百分比、后端当前消息、下一步提示与运行耗时；作品队列卡片同步显示阶段
- 历史作品管理、播放、下载、删除
- SQLite 持久化任务记录，服务重启后仍可按任务 ID 查询和补下载

网页版会保留输入框中的原始创作需求，并把自动优化后的 H3 提示词提交给生成后端；历史作品“重新编辑”优先恢复原始需求。已经符合 H3 字段规范的提示词会直接校验并提交，不重复调用模型。助手失败时会提示原因并使用原始需求提交；优化期间修改内容仍会阻止提交，避免需求与素材错配。

## 图片创作与视频全链路

工作台“图片创作”支持 Qwen Image 2.1 文生图、多参考图编辑、持久化任务、图库与 OpenAI 兼容图片 API。图片完成后点击“用作视频参考图”，即可进入视频工作台的多参考素材模式，将图片追加为参考图并继续创作，保留已有素材和视频描述。图片、视频共用本项目的 ComfyUI、Python 和 GPU 队列，无需启动另一个 Qwen 工作台，也不依赖相邻项目路径。本机已构建安装开发版，尚未发布应用更新。

正常启动工作台即可使用；默认图片页 `http://127.0.0.1:7860/image-studio/`，图片与视频使用同一个 `8188` 后端。图片任务接口为 `/api/image-studio/jobs`，OpenAI 兼容接口为 `/v1/images/generations` 与 `/v1/images/edits`，调用示例见 [Qwen 图片 API 文档](API文档-Qwen2.1图片创作.md) 或同服务的 `/docs`。API 与页面共用任务归档，执行中任务显示在图片创作的最近创作，完成图片同时进入作品管理。

“设置 → API Key”可以创建、查看、复制和分配命名密钥，也可管理停用、重置及旧项目导入。MiniMax H3 视频与 Qwen 2.1 图片使用同一套 Key，已有 Key 直接复用。复制接入信息会同时提供图片和视频地址。已有 Qwen Key 及其历史图片／参考图／任务可原值迁移，当前服务接管原 8192／8193 入口，旧调用方不必修改地址或 Key。外部 Qwen Key 只能访问自身图片和任务；本机工作台管理全部，原项目不再需要运行。

H3 视频使用主服务地址（默认 `http://127.0.0.1:7860`），提交 `/api/generate` 或 `/api/generate-upload`，查询 `/api/jobs/{job_id}`，下载 `/api/jobs/{job_id}/download`，取消 `DELETE /api/jobs/{job_id}`。第三方软件配置共用 Key 后，通过 `Authorization: Bearer <API_KEY>` 传入；传入无效、已重置、停用或删除的 Key 返回 401。旧 H3 工作台及算力节点不传 Key 时继续兼容原有调用，视频沿用原工作台的共享任务和作品访问方式。视频接口不是 OpenAI 图片接口，不使用 Qwen 的 8192／8193 兼容端口。

`GET /v1/models` 返回 Qwen2.1 与 `minimax-h3`，分别标记 `type: "image"` 和 `type: "video"`，并提供输入/输出模态及调用协议。使用 `/v1/models?type=image` 或 `?type=video` 可分别读取，`/qwen/v1/models` 和旧图片端口也支持相同筛选。列表本身不启动生成或下载模型；详情见 [模型类型与调用协议](API文档-Qwen2.1图片创作.md#模型类型与调用协议)。

兼容代码在现有 H3 0.33.4 核心上定向新增 Qwen 分支，保留原 H3 及 PyTorch 2.11。未使用图片功能的用户继续使用原稳定依赖清单；首次图片任务才从独立完整清单 `scripts/qwen21-dependencies.json` 补齐兼容代码与 GGUF。`scripts/qwen21-models.json` 描述约 15.9GB 的三份权重，缺失时从魔塔按需续传下载、校验 SHA-256；主模型采用分卷下载并校验合并，完整资源不重复下载。模型下载不占 GPU 锁，也不会因图片资源缺失而阻止原 H3 视频任务。

Qwen Image 2.1 使用 **Qwen RESEARCH LICENSE**，仅限非商用研究和评估，商业使用需向上游另行取得许可；完整许可及声明见 `third_party/qwen-image21/`。蒙版编辑与透明背景分割已接入图片 API；图片创作页面可勾选“透明背景”，使用独立 BiRefNet CPU 模型处理，首次使用按固定哈希补齐到当前项目的模型目录。

部署、发布约束与实测证据见 [开发任务 145](开发任务/145-Qwen图片创作与H3视频全链路演示.md)。早期隔离演示脚本仍保留用于诊断，正常使用无需运行。

## 浏览器工作台

Web 服务首页直接使用本地软件的同一套创作界面：概览、图片创作、视频创作、克隆中心和作品管理，底部导航、主题、素材选择、任务菜单及创作流程保持一致。Web 不提供设置页；生成配置、AI 助手、外部引擎/账号及进程管理在服务主机的桌面软件中调整。浏览器下载和 F11 全屏使用浏览器能力，连接当前访问的服务地址，不连接访问者自己的 `127.0.0.1`。

作品管理支持全部／视频／图片、关键词搜索、升降序及每页 12、24、48、100、200 项。图片可预览、下载、重新编辑和删除；重新编辑恢复原任务参数及已保存的参考图。视频沿用桌面播放、任务管理、下载和超分流程；本机和局域网浏览器均使用服务端助手优化提示词，不接收服务器密钥。清空输入不取消任务，文本参数会保存在浏览器，文件素材需要重新选择。

`desktop-workbench/src` 是共享界面的唯一源码；修改后运行 `python scripts/sync_browser_workbench.py`，用 `--check` 检查资源一致性。桌面构建及离线运行时暂存会自动同步，生成的 `web/studio/` 随 Web 一起部署。已有服务尚未重启时，首页自动兼容原有生成/作品接口；新增对比导出和日志接口在空闲时重启 Web 服务后生效。先前独立 Web 布局保留在 `/assets/legacy.html`。

本地 0.4.139 集成图片/克隆后台素材准备与真实上传进度、任务耗时、Qwen 图片提示词优化及原文回填。图片胶片支持 Ctrl 多选、Shift 连选、滚轮横移和最多 9 张批量送入视频参考区；Ctrl+Enter 可提交图片任务，提示词审阅支持分别复制原文、优化结果和实际文本。清空编辑器不取消已保存的后台任务；取消素材准备会中止传输，结果不确定的生成请求不会自动重发。所有创作页及共享模块由桌面源码单向生成，构建不再从旧 Web 副本反向复制。

0.4.140 同步更新桌面与 Web：本地 API 地址及复制按钮显示在概览“释放缓存”右侧，使用实际运行端口；Web 使用当前访问地址。启动 Web 服务只检查并补齐依赖，ComfyUI 在生成时按需启动，原“提前启动”选项已移除，旧配置不再生效。显存不足直接报告失败，不自动修改清晰度、分块或加速方案后重试；需要修改参数时由用户重新提交。界面代码响应要求缓存重验证，浏览器入口与运行脚本使用应用版本刷新缓存。

## 任务历史 API

```text
GET /api/jobs/{job_id}
GET /api/job-history?offset=0&limit=100&status=done&order=desc
GET /api/jobs/{job_id}/download
```

任务数据库默认位于 `outputs/jobs.sqlite3`。旧 `works.json` 和视频目录会在启动时自动迁移；最近作品保留原任务 ID，更早的孤立视频使用稳定的 `file:<filename>` 历史 ID。

## 准备环境

工作台 0.4.125 起，启动本地 Web 服务时先在后台检查 H3 依赖。缺失或损坏的插件从魔塔自动补齐，界面显示第一步进度；齐全时不下载。节点包约 21 MB，旧 ComfyUI 或相关 Python 依赖需要兼容处理时再下载约 55 MB 的兼容包。下载有大小和 SHA-256 校验，失败后可重试续传。关闭“模型预启动”仍会检查依赖，此步骤不加载模型。没有本地 ComfyUI 的轻量客户端及远程后端跳过本机安装。

后续版本持续携带完整清单和补齐程序，可跳过中间版本直接升级。构建与发布入口会检查该机制和魔塔依赖是否齐全；相同依赖复用已发布包，轻量升级包不内置大型依赖。开发发布流程见 [H3 依赖发布说明](scripts/installer/H3依赖发布说明.md)。

```powershell
.\scripts\prepare_env.ps1
```

默认策略：

- pip 依赖走清华源：`https://pypi.tuna.tsinghua.edu.cn/simple`
- H3 模型优先走 ModelScope：`https://modelscope.cn`
- H3 模型备选走 HF 国内镜像：`https://hf-mirror.com`
- CUDA 版 PyTorch 走官方 CUDA wheel 源，原因是当前国内 cu128 wheel 源没有匹配包
- 启动和下载脚本会清除 `HTTP_PROXY`、`HTTPS_PROXY`、`ALL_PROXY`

如果只想先安装依赖、不下载模型：

```powershell
.\scripts\prepare_env.ps1 -SkipModels
```

之后单独下载模型：

```powershell
.\.venv\Scripts\python.exe .\scripts\download_h3_models.py
```

## 启动

```powershell
.\scripts\start_web.ps1
```

默认地址为 `http://127.0.0.1:7860`。启动时若 Web 或本机 ComfyUI 端口被其他程序占用，会临时选择空闲端口；以终端打印或工作台设置显示的实际地址为准。桌面 API、预览、克隆与画布自动跟随，不修改固定配置、不停止其他程序。

## 工作台源码开发预览

先启动工作台 Web 服务，在仓库根目录运行 `npm --prefix desktop-workbench run preview`，然后在 Codex 内置浏览器打开 `http://127.0.0.1:18788/`。默认连接 `http://127.0.0.1:7860`，若工作台显示其他本机端口，可加 `-- --backend http://127.0.0.1:7861`。如需更改预览页端口，使用 `-- --port 18789`。

直接修改 `desktop-workbench/src/` 下的 HTML、CSS 和 JavaScript。保存后预览自动刷新，并恢复当前页面和已保存草稿。开发页使用当前工作台的真实接口，素材上传、视频和图片生成、克隆、队列及作品均进入该后端。只需要离线调整布局时，可运行 `npm --prefix desktop-workbench run preview -- --mock` 使用示例数据。需要验证桌面原生文件选择、应用更新等操作时，使用 `npm --prefix desktop-workbench run dev`。

AI 片场的布局和交互源码位于 `desktop-workbench/ai-set/`。首次预览 AI 片场前可运行 `npm --prefix desktop-workbench/ai-set ci` 安装其前端依赖。预览按需在内存中生成片场的 JS 和 CSS。布局确认后，若改过片场源码，先运行 `npm --prefix desktop-workbench/ai-set run build`。然后照常执行项目构建，生成桌面程序或升级包。

## 算力节点与轻量客户端

高性能主机安装完整环境后运行 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_compute_node.ps1`，节点默认监听 `0.0.0.0:7890`。其他 Windows 电脑安装轻量工作台，在“设置 → AI 助手 → 算力节点”输入 `主机 IP:7890` 并点击“连接并使用”。省略端口会补 `7890`；公网穿透把节点 `7890` 映射到其他端口时，输入 `公网 IP:映射端口`。生成、深度视频、任务、作品预览/下载与 2× 超分统一使用节点。

已有工作台通过原自动更新入口升级到 0.4.90，即可选择算力节点，无需单独安装客户端。新用户也可使用 `powershell -NoProfile -ExecutionPolicy Bypass -File scripts/installer/build_node_client.ps1` 构建的独立轻量安装包；它只含桌面程序，不含 Python、ComfyUI 和模型。局域网需允许节点入站端口。现有节点 API 不提供多用户鉴权，公网穿透应在外层使用 VPN 或具备 HTTPS 和身份认证的网关；不要直接公开裸端口。详细配置与验收见 `开发任务/094-算力节点接入.md`。

当前 AutoDL 服务器的 H3 实际配置、公共模型挂载、依赖与新机复现步骤见 [云服务器部署方法](云服务器部署方法.md)；包含 2026-10-28 实机配置归档与完整公共模型引用。客户端接口示例见 [局域网 API 调用文档](API文档-局域网调用.md)。

## 当前 16GB 显存建议

首次测试建议使用：

- 分辨率：`0.2MP 16:9 - 608x352`
- 时长：`2`
- Steps：`8-12`

标准与 SageAttention 模式的 Steps 只要求为不小于 4 的整数，不设置最高值。极高步数会线性增加生成耗时，并可能因实际内存、显存或运行时资源不足而失败。Turbo 方案按其模型设计固定使用 8 steps。

H3 在 16GB 显存上依赖低显存 offload，生成速度会明显慢于小型视频模型。

本地分辨率列表默认显示 49 个预设，覆盖 21:9、16:9、4:3、1:1、3:4、9:16 六种画幅，各画幅最高为短边 768 的基准尺寸。例如 16:9 为 1344×768，9:16 为 768×1344。MP 是近似档位，实际像素量受 32 像素对齐影响。启动 Web 服务前设置 `MINIMAX_HIGH_RESOLUTION_PRESETS=false` 可切换至 18 个基础预设。工作台与经典克隆中心共用这份列表，历史任务的分辨率标识仍可用于原有 API 请求。

生成页和克隆中心使用“画幅比例 + 分辨率”两个下拉框，尺寸列表只显示当前比例的选项；切换比例尽量保留像素档位，历史任务和草稿会同步恢复两个控件。克隆导入视频时自动匹配比例，随后可手动选择。

工作台中的“办公显存预留”会在下次重启服务时以 `--reserve-vram` 限制模型显存预算；模型权重优先驻留系统 RAM，并由 DynamicVRAM 分段换入 GPU。Windows 桌面和其他 GPU 程序仍会占用共享显存，若当前空闲显存低于预留值，新任务会被门禁暂停。

开启“任务结束释放缓存”后，后端在 GPU 串行锁内执行独立清理任务，并等待清理完成后再开始下一条生成，关闭工作台页面也能生效。104 节点会显示参考画面、音频和文本编码的真实阶段，并记录每个阶段的实际耗时。

104 同一阶段默认连续 600 秒无新进展时判为异常，可通过 `MINIMAX_H3_CONDITIONING_TIMEOUT_SECONDS` 调整（最小 60 秒）。其他节点至少允许 1800 秒无进展；低显存深度生成采用更长采样容错。后端连续 120 秒无响应也会触发恢复：先精确取消当前任务，30 秒仍未退出时仅重启本项目独占的本机 ComfyUI。远端节点、其他程序占用的端口或队列中存在其他 ComfyUI 任务时，返回明确错误并要求人工处理；异常任务不会自动重新提交。

生成加速方案可在工作台“设置 → 生成加速”中选择：

- `标准 Attention`：兼容优先，使用原始 `res_multistep` / `simple` 采样。
- `SageAttention`：注入 KJNodes Sage Attention 节点。
- `Turbo 8-step LoRA`：注入 `LoraLoaderModelOnly`，自动使用 `Euler`、`Beta` scheduler 和 8 steps；LoRA 文件位于 `vendor/ComfyUI/models/loras/`。
- `Turbo 8-step + SageAttention`：先注入 Turbo LoRA，再串接 SageAttention，并自动使用 8 steps；组合模式需要更多显存，建议先用小分辨率验证稳定性。

首次准备环境时，`scripts/download_h3_models.py` 会自动下载约 1.95GB 的 Turbo LoRA；也可单独运行该脚本续传缺失文件。四种方案都复用现有 `/api/generate` 与 `/api/generate-upload` 接口，API 无需增加参数。

选择 Turbo 后，新任务会自动连接 Turbo LoRA，再使用 8 步采样；缺少 LoRA 节点、后端未识别到模型文件、工作流旁路 LoRA 或强度无效时会明确阻止生成。任务 API 的 `acceleration_mode` 保存提交时模式，后续切换配置不改变已排队任务。单独填写 `steps=8` 不会自动切换到 Turbo。工作台使用原子保存，并区分“已保存”和服务实际“已生效”；启动环境变量覆盖工作台配置时会提示不一致。

## NSFW 模型方案

工作台“设置 → 内容模型”提供默认关闭的 `NSFW` 开关和两种可选方案：

- `AfterMidnight v1.2 · Ref2VA`：仅对多参考素材任务生效，strength 1.0，使用标准 INT8 文本编码器及 `Euler + Beta`。
- `NaughtyTimes v3 · 标准编码器`：仅对文生视频和首尾帧模式生效，使用适配当前 pruned base 的 `rank64_pruned_NOADALN` LoRA，strength 0.5，复用已验证的标准 INT8 编码器及 `Euler + Simple`。
- `NaughtyTimes + Heretic · 实验`：与上一方案使用同一 LoRA，但切换到 Heretic NVFP4 文本编码器。上游只在 Blackwell `sm_120` 实测并注明 NVFP4 需要硬件支持，RTX 40 系 Ada `sm_89` 仅作为实验兼容方案。

不匹配所选方案的生成模式不会错误加载 NSFW 模型。两种方案都可以与 Turbo/SageAttention 组合；Turbo 仍固定 `Euler + Beta + 8 steps`。任务记录中的 `nsfw_enabled` 和 `nsfw_profile` 保存提交时实际应用状态，之后切换设置不会改变已排队任务。

下载脚本固定使用 `https://hf-mirror.com` 国内镜像，支持自动断点重连，并校验官方文件大小和 LFS SHA-256。模型保存到：

```text
vendor/ComfyUI/models/loras/AfterMidnight_ref2va_h3_sexytime_rank64-v1.2.safetensors
vendor/ComfyUI/models/loras/SexGod_NaughtyTimes_v3_rank64_pruned_NOADALN.safetensors
vendor/ComfyUI/models/text_encoders/qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors
```

参考图建议：

- 支持 `png`、`jpg`、`jpeg`、`webp`
- 单张不超过 `20MB`
- 推荐参考图比例和当前分辨率预设一致
- 多参考图模式下，提示词中建议明确引用 `<Picture 1>`、`<Picture 2>` 等编号
- 参考视频支持 `mp4`、`mov`，单个不超过 `50MB`，时长 `2-15` 秒
- 非 24 FPS 参考视频会在上传时自动转为 24 FPS；提示词中使用 `<Video 1>`、`<Video 2>` 引用
