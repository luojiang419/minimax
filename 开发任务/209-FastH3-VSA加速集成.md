[CODEX_LONG_TASK_CONTINUE_V3]

# 工作台统一分支集成与 FastH3 VSA

- 当前状态：所有本地分支已合入 `feat/workbench-unified`，无遗漏分支。统一功能已接入正常入口 `G:/app/minimax/MiniMax-H3-Workbench.exe` 及配套 G 盘源码；正常桌面启动链实际分配 Web 7860、ComfyUI 8188。外部模型管理、目录识别、组件下拉、保存与刷新保留已在该服务真实验证，不依赖临时 8786。
- 下一步：0.4.150 已正式发布到魔塔，公开安装包 SHA-256 与 latest.json 回读均通过，本次交付完成。可在工作台检查更新；本机 G 盘正在运行的同功能候选仍显示 0.4.149，未在发布任务中擅自安装升级包或重启用户工作台。
- 最近验证：综合 pytest 228 passed、725 subtests passed；最后 H3 路径边界修复后定向复测通过（详见 `.tmp/unified-final-boundary-tests.log`）。Rust 助手 13 passed、1 个显式联网测试 ignored；JS 6 passed；cargo check、完整依赖发布约束、Web 同步检查通过。真实 H3 外部主模型/编码器/LoRA 生成成功，音视频完整解码退出 0。
- Git：当前统一分支 `feat/workbench-unified`，功能代码提交 `d020c08`，正式版本提交 `4ee1959`；已合入 VSA、外部模型、助手总开关、完整安装器、源码快照和发布历史。2026-10-22 当日首次同步已完成，本阶段按规则不再自动 push。
- 限制：VSA 仅支持文生音视频，固定专用模型且不叠加自定义 LoRA；标准/Turbo 可使用外部 H3 LoRA。Krea2 工作流与入口已集成，未下载 Krea2 大型权重或声称其实际推理通过；完整安装器未做全新 Windows 全量实装。正式发布版本为 0.4.150；正常启动及 H3 生成已实测，保留上述未实测范围。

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

## 正常工作台启动链路（2026-10-22）

用户要求功能跟随正常工作台实际端口，不以临时 8786 为交付。根因为正常入口仍是旧二进制，且 G 目录 Web 源码未接入统一功能。通过 `scripts/installer/build_workbench.ps1` 成功构建，依赖发布约束通过；产物 `release/normal-launch-unified/MiniMax-H3-Workbench-Setup-0.4.149.exe`、`h3-build-receipt.json`。未递增正式版本或更新公网 latest.json。

对 G 工作区逐文件进行三路合并和已知功能分支对照，保护原有修改，更新 75 个相关源码文件及工作台 EXE，再从保留的桌面源码同步 Web。原 EXE 与待更新源码备份于 `G:/app/minimax/backup/v055-normal-startup-unified/`，集成凭据 `outputs/unified-validation-20261022/normal-launch-integration.json`。G 盘 EXE 与本次构建结果 SHA-256 均为 `70e4b8794ea7e1f6e7187f729b1b86d958640f760be38b52604a298fce0f818d`。WebView 缓存标识及脚本版本已更新，避免旧资源残留。

通过正常 EXE 自带 `--start-local-service` 入口调用同一 `start_service_blocking`，确认桌面父进程实际启动 G 目录 Python Web 服务，`service-endpoints.json` 分配 7860/8188。此前桌面截图工具报 `FrameArrived timed out`，因此保存原生可访问性树核对功能入口，并在正常 7860 页面验证界面与 API，不把临时服务当作正常启动验收。实际截图 `normal-launch-models.png`，原生入口树 `normal-launch-desktop-ax.txt`。

7860 实际模型库扫描识别 10 个组件；H3 两个编码器均可下拉，保存明确组合后刷新候选和选择仍保留。正常服务实际任务 `0498368f-2430-4f54-8547-242fb2448ef2` 成功完成，使用外部模型配置快照，首次生成按需启动正常 8188 后端；未改变原 SageAttention 设置。608×352、请求 2 秒、8 步，总运行 159.254 秒（包含首次后端启动与加载），成片 56 帧、2.333 秒，H.264/AAC。完整 ffmpeg 解码退出 0，抽帧为正常水面帆船。内嵌 prompt 图确认主模型、文本编码器、视频 VAE、音频 VAE 四个外部虚拟路径实际进入加载器；证据 `normal-launch-verification.json`、`normal-launch-workflow.json`、`normal-launch-video.mp4`、`normal-launch-models-h3.png`。验证脚本最初 ffprobe 编码及元数据字段读取不匹配，修正为 UTF-8 / prompt 后直接复核同一成功成片，未重复生成。

端口发现、端口切换后重连、视频/图片/克隆生成及共享 Web 浏览器回归共 25 passed（88.35 秒）。修正旧测试夹具，补齐实际使用的 service_endpoint、助手开关和 node-info 响应；生成提交不再被夹具的连接探测误阻断。完整依赖约束、Web 同步检查和 git diff --check 均通过。业务源码无 8786/8767 硬编码。

## 魔塔正式发布 0.4.150（2026-10-22）

用户明确要求发布。已读取公开 updates/latest.json，当前为 0.4.149，因此递增至 0.4.150；新建 release/workbench-unified-0.4.150 构建目录，保留原同版本本地候选。使用标准构建与发布脚本，依赖清单未变，禁止覆盖已发布依赖版本。

发布完成：标准 build_workbench.ps1 与 publish_modelscope_update.ps1 均成功。H3/Qwen 完整快照 20261021-vsa-2 公开下载整包校验通过；图片模型元数据及匿名 Range、透明背景依赖整包及 4 个模型文件完整校验通过。未覆盖或重复上传已有依赖。安装包 6745476 字节，SHA-256 `2fb29d5d063856bc70298e39c822a25492620814c03343df7feb1686ea762d36`，匿名整包回下载通过后才更新 updates/latest.json；最终公开 latest 与本地清单完全一致。相关发布/公开接口测试 28 passed。证据 `release/workbench-unified-0.4.150/` 下 h3-build-receipt.json、h3-dependencies-verification.json、public-installer-verification.json、publication-verification.json；日志 `.tmp/publish-0.4.150-{build,release,tests}.log`。
