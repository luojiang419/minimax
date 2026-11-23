# NaughtyTimes 与 Heretic 可选部署

状态：已完成
当前阶段：4/4
最后更新：2026-09-09 17:42

## 当前状态

已核对 `revolverocelot1/ComfyUI-MiniMax-H3-L4-Workflows`、NaughtyTimes 上游和本机资源。仓库文档使用 Civitai NaughtyTimes v2 与 Heretic NVFP4；同作者已在 Hugging Face 发布更新的 NaughtyTimes v3，国内 `hf-mirror.com` 可用。

后端三 profile、动态 encoder/LoRA、任务冻结、数据库迁移、模型发现和控制面板选择已实现。NaughtyTimes 与 Heretic 已通过国内镜像下载并完成独立 SHA-256 校验；`NaughtyTimes + Heretic` 已在 RTX 4070 Ti SUPER 上完成真实 3 秒视频生成。无阻塞问题。

## 下一步

下一步首先执行：

当前任务已完成。日常使用优先选择 `NaughtyTimes v3 · 标准编码器`；Heretic 方案已验证完整视频可生成，但在 Ada 上仍属于 emulated ops 实验路径。

## 当前 TODO

- [x] 核对目标仓库实际 workflow、模型组合和硬件边界。
- [x] 确认国内镜像模型 revision、文件大小和 SHA-256。
- [x] 实现后端 NSFW profile、动态文本编码器和 LoRA 链路。
- [x] 实现设置页方案选择与旧配置兼容。
- [x] 扩展国内镜像断点下载并完成两个模型下载。
- [x] 增加专项测试并执行全量回归、界面和运行检查。
- [x] 构建 `0.4.0`、更新发布入口、备份、提交并推送。

## 最近验证状态

- 静态检查：Python/Node 语法、Rust fmt、git diff check 通过
- 单元测试：Python 全量 101 项通过；新增 profile 后专项 18 项通过；Node 4 项、Rust 6 项通过
- 编译：Tauri `0.4.0` 最终 Release 通过
- 运行测试：桌面/窄屏设置交互通过；模型 size/SHA-256、ComfyUI 文件发现通过；Heretic conditioning 编码 27.23 秒成功；NaughtyTimes + Heretic 真实 3 秒视频生成通过
- 最近 Git commit：`a2f17d6 docs: complete NSFW model integration`
- 最近功能 commit：`f2be2c7 feat: add selectable NaughtyTimes NSFW profiles`

---

## 任务目标

在不破坏现有 AfterMidnight 的前提下部署 NaughtyTimes + Heretic NSFW 方案，在控制面板设置中提供可选项，默认仍关闭 NSFW。所有可从 Hugging Face 获取的大文件固定使用国内镜像，避免代理流量。

## 当前项目现状

- 本机为 RTX 4070 Ti SUPER 16GB、128GB RAM，当前项目固定 `--lowvram` 并支持 RAM offload。
- 已有 AfterMidnight v1.2，设置为单一 `nsfw_enabled` toggle，且只对 Ref2VA 生效。
- 基础模型 `minimax_h3_fl2va_pruned_int8_convrot.safetensors` 为 pruned INT8。
- 原仓库推荐 NSFW workflow 实际只连接 LoRA、Euler 和 Simple scheduler，没有 README 声称的 SpeedStack 节点；不移植其 Linux notebook、核心文件正则补丁或伪 SpeedStack。
- 当前 G 盘剩余约 154GB，新增模型约 15.17GiB，空间足够。

## 技术方案

- 增加 `nsfw_profile`：`aftermidnight` / `naughtytimes_standard` / `naughtytimes`，旧配置缺字段时默认 `aftermidnight`。
- AfterMidnight：仅 `references`，strength 1.0，标准 encoder，Euler + Beta。
- NaughtyTimes：仅 T2V/I2V（当前 `keyframes` 模式），strength 0.5；提供标准 INT8 encoder 安全方案和 Heretic NVFP4 实验方案，均使用 Euler + Simple；Turbo 组合仍使用 Turbo 的 Beta/8 steps。
- 任务保存实际应用的 profile；不兼容模式不加载 NSFW 模型，避免错误套用。
- ComfyUI object info 同时检查所选 LoRA 和文本编码器文件；prompt 校验按具体文件名检查完整链路。
- 下载固定 revision、大小与 SHA-256，只使用 `hf-mirror.com`，沿用 `.part` Range 续传和自动重连。
- 设置页保留总开关，新增三个 profile 选项；关闭时仍可预选方案，开启后影响新提交任务。

## 模型来源

- NaughtyTimes repo：`SexGod1979/NaughtyTimes-MiniMax-H3`
- revision：`cc027ae9e393578cf646f228d37c29b81bbf6cce`
- 文件：`SexGod_NaughtyTimes_v3_rank64_pruned_NOADALN.safetensors`
- size：596,446,152 bytes
- SHA-256：`22466f81d4dc6a990e810aa2a57edf579015acb8ffc15e3f562ec21e82f9d0dd`
- Heretic repo：`sakamakismile/Qwen3-VL-32B-Heretic-MiniMax-H3-NVFP4`
- revision：`2814607c9e6034e2cf2c76da82f996d179567551`
- 文件：`qwen3vl_32b_heretic_minimax_h3_nvfp4.safetensors`
- size：15,683,129,587 bytes
- SHA-256：`a166c7bbbe66a22065159e478335fee4a633c4a3e3bb34c8e8ac4cc91bf4996f`

## 文件 / 模块清单

预计修改：

- `app/config.py`
- `app/h3_workflow.py`
- `app/acceleration.py`
- `app/comfy_client.py`
- `app/jobs.py`
- `app/job_store.py`
- `control-panel/src/index.html`
- `control-panel/src/main.js`
- `control-panel/src-tauri/src/main.rs`
- `scripts/download_h3_models.py`
- `tests/test_nsfw_model.py`
- `README.md`
- 控制面板版本文件

## 开发阶段

- [x] 阶段 1：上游、镜像和兼容性分析
- [x] 阶段 2：后端 profile 与模型链路
- [x] 阶段 3：控制面板和模型下载
- [x] 阶段 4：整体验证、构建与交付（待 Git 收尾）

## 验收标准

- NSFW 默认关闭，旧设置继续选择 AfterMidnight，不改变现有行为。
- 设置页可选择 AfterMidnight、NaughtyTimes 标准编码器或 NaughtyTimes + Heretic 实验方案，并正确持久化。
- AfterMidnight 仅 Ref2VA 加载；NaughtyTimes 仅 T2V/I2V 加载。
- NaughtyTimes 使用 pruned NOADALN v3、strength 0.5、Heretic encoder、Euler + Simple。
- 与 Turbo/Sage 组合时链路连续且采样规则正确。
- 缺少所选 LoRA 或 Heretic encoder 时在 GPU 采样前明确失败。
- 排队任务保留提交时实际 profile，数据库/API 可追溯。
- 两个模型通过国内镜像下载并通过大小、SHA-256 校验。
- Python/Node/Rust 测试、Release 构建、桌面/窄屏界面验证通过。

## 已完成内容

- 完成原仓库静态审查，确认 README 与实际 workflow 的 SpeedStack 描述不一致。
- 找到 NaughtyTimes v3 国内镜像，并根据当前 pruned base 选择 NOADALN 文件。
- 确认 Heretic encoder 国内镜像可用。

## 当前关键修改

- 仅新增本任务文档，产品代码尚未修改。

## 已知问题

- NaughtyTimes v3 作者只声明 T2V/I2V；不将其扩展到 Ref2VA，Ref2VA 继续使用 AfterMidnight。
- Heretic 文件较大，镜像下载预计需要较长时间；必须保持自动断点续传。
- Heretic NVFP4 上游只在 Blackwell `sm_120` 实测；RTX 40 系会使用 emulated ops。已完成真实 3 秒视频生成，但标准编码器方案仍更适合日常稳定使用。
- 不采信目标仓库未经实际节点连接支持的“SpeedStack 3×”宣传。

## 开发日志

- 2026-09-09：完成目标仓库、模型兼容性、本机资源和国内镜像核对，启动开发。
- 2026-09-09：完成三 profile 实现、双模型国内镜像下载、独立哈希、界面验证与 Heretic conditioning 实际编码。
- 2026-09-09：发布 `MiniMax-H3-Control-v0.4.0.exe` 与稳定入口，Release SHA-256 为 `ae5dc833de38ba5ca379cff63690cbd4b5c7d0ff6be39aad3e634a6e2145bb57`。
- 2026-09-09：创建 `backup/v049-naughtytimes-heretic-profile`，功能提交为 `f2be2c7`。
- 2026-09-09：使用环境覆盖 `turbo_8step_sage + naughtytimes` 完成真实 T2VA 验收。Web job `7083dced-a9e5-4110-8763-36897159c98c`，Comfy prompt `9d8e05e3-c367-4db1-9b86-03c4d8a3cb79`；608×352、3.042 秒、24 FPS、73 帧、H.264 + 32kHz 双声道 AAC。任务耗时 150.06 秒，Comfy 执行 134.10 秒，采样 100.73 秒。日志确认 Heretic MixedPrecisionOps、`emulated ops: nvfp4`、SageAttention、19,995MB staged diffusion 和 208 patches；`ffmpeg` 完整解码通过，首中尾帧检查无黑屏、明显畸变或身份漂移。输出 `outputs/web/9d8e05e3-c367-4db1-9b86-03c4d8a3cb79.mp4`，SHA-256 `82310b370d9cacf829bbab484102860da3db1fd8825ae53fbcf177d97cdaf694`。测试后请求卸载模型并停止 7860/8188，未改写持久设置。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]

新会话启动：

1. 阅读项目规则
2. 阅读本任务文档
3. 检查 Git branch
4. 检查 git status
5. 从“下一步”直接继续
6. 不重复已经完成的阶段
7. 不重复询问已经确认的问题
8. 继续遵守本协议
