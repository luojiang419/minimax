[CODEX_LONG_TASK_CONTINUE_V3]

# 工作台统一分支集成与 FastH3 VSA

- 当前状态：所有本地分支已合入 `feat/workbench-unified`，无遗漏分支。8786 已运行统一源码，外部模型管理入口真实可见；H3 主模型/编码器/多 LoRA 与强度、队列配置快照、补齐/校验进度、助手总开关均已集成并验证。
- 下一步：本次代码开发与验收完成。后续若发布新安装包，使用既有标准构建/发布流程；尚未发布新版本。共享 G 工作区保留原有改动，统一代码位于 `D:/data/codex/work/h3-vsa/minimax`。
- 最近验证：综合 pytest 228 passed、725 subtests passed；最后 H3 路径边界修复后定向复测通过（详见 `.tmp/unified-final-boundary-tests.log`）。Rust 助手 13 passed、1 个显式联网测试 ignored；JS 6 passed；cargo check、完整依赖发布约束、Web 同步检查通过。真实 H3 外部主模型/编码器/LoRA 生成成功，音视频完整解码退出 0。
- Git：当前统一分支 `feat/workbench-unified`，已合入 VSA、外部模型、助手总开关、完整安装器、源码快照和发布历史；最终代码/记录随本地提交保存。2026-10-22 当日首次同步已完成，本阶段按规则不再自动 push。
- 限制：VSA 仅支持文生音视频，固定专用模型且不叠加自定义 LoRA；标准/Turbo 可使用外部 H3 LoRA。Krea2 工作流与入口已集成，未下载 Krea2 大型权重或声称其实际推理通过；完整安装器未做全新 Windows 全量实装。正式发布版本仍为 0.4.149，本阶段未构建/发布新安装包。

## 真实生成结果

RTX 4070 Ti SUPER 16GB，Torch 2.11.0+cu128，ComfyUI 0.33.4，Kitchen 0.2.39；两个方案均在后端重新启动后运行。相同提示词、seed=20261021、608×352、请求时长 5 秒；音视频实际 124 帧/5.167 秒。

| 方案 | 步数 | 任务运行耗时 | 采样节点耗时 |
| --- | --- | --- | --- |
| 标准 | 12 | 249.295 秒 | 179.85 秒 |
| FastH3 VSA | 4 | 142.331 秒 | 63.37 秒 |

本次整套方案耗时减少 42.9%，约 1.75 倍速度。比较包含专用蒸馏模型、步数和注意力实现差异，不能归因于 VSA 内核单独加速；这是本机单次样本，不保证所有分辨率、显卡或提示词相同比例，也不代表与标准模型画质等同。模型下载和后端重启不计入生成耗时。

标准任务 `d13ef3a2-7eea-4621-a0ec-e2a965ad2443`；VSA 任务 `80a2cdfa-5874-4873-bd77-658a155514dc`。成片均为 H.264 视频和 AAC 音频；VSA 全片 ffmpeg 解码退出 0，抽帧为正常海面帆船。成片内嵌真实工作流通过严格 VSA 契约验证。日志确认 `kernel_calls=200 dense_fallbacks=0 errors=0`。

证据目录：`outputs/vsa-validation-20261021/`，包含 `results.json`、两个 completed/ffprobe/actual-workflow JSON、两段 MP4、抽帧、`vsa-kernel.log`、`verified-model.json`、`modelscope-source.json`、`clean-install.json` 和 `final-status.json`。复用脚本：`scripts/validate_h3_vsa.py --api http://127.0.0.1:8786 --duration 5 --resume --output outputs/vsa-validation-20261021`。

## 技术路线与模型

作者 V1.7 公开视频 `https://www.bilibili.com/video/BV13Qem6kEpn/` 的标题说明 VSA 和 Fast H3 支持，但内部代码未公开。本实现使用公开可审计的同类 learned VSA 路线，不声称逐行复现其私有实现或使用其宣传速度代替本机测量。

节点固定 `exportAnything/ComfyUI-FastH3-VSA` 提交 `c1798183d89f7143d021c16507e4bb7ac0b3decc`，保留许可证和上游补丁；配置为四步 simple/res_multistep、10% keep、min_tokens=0、failure_mode=error，不允许静默 dense 回退。

专用权重 `minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors`，22898594920 字节，SHA-256 `7221ae65d78780354d51e5048d29728d9f1f8fb9baf50b1dd3df85f5101413d3`。魔塔 `Kijai/MiniMax-H3-experimental` 有同一文件，固定提交 `cf077746e92340c65cf13b54f6b4066b23a0b74b`，已设为下载首选；HF 固定提交为备用。

国内源实际完整下载约 15 分钟，整文件 SHA-256 和 50 层 gate 校验通过。模型安装在 `G:/app/minimax/vendor/ComfyUI/models/diffusion_models/`，独立后端通过 extra_model_paths 复用，没有覆盖已有模型。

旧 HF 手工分段合并文件整文件 SHA-256 不符，未用于加载；多点 Range 抽查不能替代整文件校验。官方 Xet 下载中断后保留约 15.3GB 缓存。自动审批拒绝了删除本任务废弃下载缓存的操作，因此旧分段、坏合并文件与 Xet 缓存仍保留，不影响已验证的模型使用；未绕过审批继续删除。

## 自动重启与依赖验收

下拉切换先保存方案，再异步请求后端重启。等待已有任务与 ComfyUI 队列空闲，并获取共享 GPU 执行锁后才停止本项目拥有的进程；Web 与任务记录保持在线。重启期间拒绝新视频提交，首页持续显示等待/重启中，失败明确显示，完成恢复就绪。首页真实截图 `restarting-home.png`；最终状态 ready=true、restarting=false、vsa_model_ready=true。

独立预览 Web `http://127.0.0.1:8786`，ComfyUI `8288`，后端目录 `D:/data/codex/runtime/h3-vsa/ComfyUI`。没有停止共享 G 盘服务或改动其配置。

完整依赖版本 `20261021-vsa-2`，本地包 `D:/data/codex/runtime/h3-vsa/dependencies-v2`。H3/Qwen 清单引用同一完整快照，含 KJNodes、H3-Optimizations、VSA、gate 支持和 Kitchen 0.2.39，避免图片兼容层回退。

初次恢复发现 KJ SageAttention 注册节点遗漏，已修复完整快照。模拟 0.20.0 缺插件环境真实启动，六类必需节点全部注册；第二次检查禁止联网仍通过。按规定发布脚本上传后，匿名完整回下载 SHA-256 校验通过，凭据 `.tmp/vsa-dependencies-verified.json` 的 public_manifest_matches/nodes_verified/backend_verified 均为 true。没有覆盖已发布版本或发布应用。

既有排除项 `tests/test_h3_oom_retry.py::test_depth_generation_retries_same_job_with_smaller_chunks` 要求自动重试，但 HEAD 已明确遇 OOM 不自动降档或重试；本轮不改变该既有行为。

## 统一集成阶段（2026-10-22）

用户明确授权合并所有分支。盘点只有 5 个本地分支存在独立提交：assistant-master-toggle、complete-one-click-installer、krea2-external-models、release/workbench-0.4.148-modelscope、sync/source-20261021，现均已合入统一分支。保留当前 0.4.149 和较新的异步提交队列、源视频编辑行为，避免旧分支覆盖；新增旧分支有效功能仍需集成测试。共享 G 目录的用户未提交修改及运行数据保持原样，不混入凭据/运行配置。

## 统一集成最终验收

- 全部本地分支祖先检查通过，证据 `outputs/unified-validation-20261022/branch-integration.json`。较旧分支只带入有效新增功能：保留当前版本、异步提交队列和源视频编辑行为，未复活已移除的本地 Qwen 自动优化流程。
- 已将外部模型设置前后端真正合入当前 Web/桌面唯一源码及静态副本。模型路径原位复用；H3 可分别替换主模型、Ref2VA、文本编码器、视频/音频 VAE、Turbo，额外多个 LoRA 可分别设置强度。未指定 H3 组件沿用默认，明确无效的外部路径报错；VSA 专用主模型不被普通模型配置覆盖。
- H3 任务提交时保存外部模型配置快照，后续改设置不改变已排队任务。专用补齐状态随任务保存，中心弹窗显示下载/校验百分比与后端 MB 信息，结束/失败后清除补齐状态；修复旧 CSS 只在采样 ETA 存在时才显示百分比的问题。
- 助手总开关已接入 Web 设置命令、原生命令和真实提交快照；实际关闭、刷新保持、恢复开启均通过。补齐源码加入安装入口与发布约束，完整安装器资源目录也包含当前 VSA 专用模型。
- 公开风格 LoRA：`fal/MiniMax-H3-Realism-People-LoRA`，魔塔固定 revision `00d43365ffe58def49f6ba7ec9db8f1f49b01ee6`，文件 `h3-realism-people-t2v-i2v-r2v.safetensors`，131229656 字节，SHA-256 `acc529601d2da117fb81179e76c56e488a3beab1171659d305f04fa3655b787e`，触发词 `r34l1sm`，强度 1.0。
- LoRA 安装在 `D:/data/codex/runtime/h3-external-loras/`，通过真实设置页识别并保存，再从 API 提交 5 秒、608×352、12 步、seed=20261022 的咖啡馆人像视频。任务 `6286cc59-09f3-4368-82b1-7e744d2070b4`，运行 339.620 秒；后端 104 项补丁实际加载，内嵌图确认外部主模型、编码器和 LoRA 虚拟路径均在采样链内。
- 成片 `public-style-lora.mp4`：H.264/AAC，124 帧、5.167 秒；ffmpeg 完整解码成功，抽帧已检查。早期验证脚本在成功出片后用了错误的 CLIP 节点编号，已独立从真实图按加载器类型核验通过，无需重跑生成；这不是推理失败。
- 验证结束恢复原 VSA 模式和默认组件，公开 LoRA 文件及识别路径保留，用户可在外部模型管理中添加；不让测试 LoRA 与 VSA 产生冲突。未改共享 G 服务设置。
- 主要证据位于 `outputs/unified-validation-20261022/`：公开模型来源/哈希、保存的配置、任务、成片、ffprobe、真实工作流、`lora-verification.json`、`external-models-live.png`。补齐进度浏览器夹具截图 `outputs/shared-browser-workbench/model-provisioning-fixture.png`（明确为 UI 回归夹具，不冒充真实 23GB 下载）。

## 模型库目录自动识别（2026-10-22）

用户选择或粘贴 `model` / `models` 目录后自动递归识别支持的模型。设置页新增“模型库目录”，目录选择后立即扫描，粘贴路径自动扫描；结果分别填入 Qwen2.1、Krea2、H3 行。只有一个组件候选时自动选中，多个候选明确保留供用户选择；不自动保存或启用 LoRA。单文件识别同时支持查找名为 model 或 models 的配套根目录。扫描共用文件列表和头信息缓存，不加载 GPU 或复制权重；过期的异步扫描结果不覆盖新路径。

实际 8786 扫描 `G:/app/minimax/vendor/ComfyUI/models`，18 个文件识别出 Qwen2.1、H3 共 10 个组件；Qwen 完整组件自动选中，H3 两个文本编码器报告多个候选。真实浏览器自动扫描及候选填入已验证，截图 `outputs/unified-validation-20261022/model-directory-auto.png`，完整结果 `model-directory-real-scan.json`。后端/浏览器/发布约束 46 项测试通过，cargo check、JS 语法和 Web 同步检查通过。当前 8786 已加载此功能；仍未发布新安装包。

## 多候选组合与外部拖拽引用（2026-10-22）

新增跨目录候选 sources 与 H3 显式 default_roles；重复识别新目录或拖入文件保留旧候选，保存/刷新后仍可逐组件下拉组合。相同文件名显示完整路径区分，H3 主模型/编码器/VAE 可分别选默认或外部组件。

模型库区域、模型行、每个组件及 LoRA 区域接收外部目录、safetensors/GGUF 文件和 file URI/完整路径。直接路径引用服务主机原文件；普通浏览器 File 不提供绝对路径时，读取前 64KiB 指纹和文件大小，在用户已登记模型库中匹配原文件，不上传大权重。首次引用未登记目录或客户端文件不在服务主机上时明确提示登记主机目录，不伪造路径或悄悄复制/上传模型。目录拖入支持异步分批读取，过量文件提示使用目录扫描。

本阶段完成：63 项相关测试通过，覆盖跨目录下拉组合、字段定向拖入、浏览器 File 指纹引用、目录分批遍历、多文件 drop 数据保护、保存后候选重现；cargo check、JS 语法和 Web 同步检查通过。8786 真实模型库显示两个 H3 编码器和默认组件下拉选项，131229656 字节公开 LoRA 通过文件头指纹成功定位原文件，未改变已保存配置。证据 `model-drop-real-api.json`、`model-combination-dropdown.png`，浏览器拖拽回归截图 `outputs/external-model-validation/model-drop-reference.png`。此实现保留 Tauri 原 dragDropEnabled=false，不抢占现有图片/视频素材拖入。
