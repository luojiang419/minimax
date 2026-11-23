# NSFW 模型按需加载

状态：已完成
当前阶段：4/4
最后更新：2026-09-09 16:20

## 当前状态

目标模型已通过 `hf-mirror.com` 下载到 ComfyUI LoRA 目录，大小与官方 LFS SHA-256 校验一致。后端按需注入、组合链路校验、队列状态冻结、数据库迁移、控制面板默认关闭开关和窄屏滚动均已完成。

Python/Node/Rust 全量测试、Release 构建及 980×720/390×700 界面验证通过。当前无阻塞问题；未启动 GPU 后端，也未提交真实视频生成。

## 下一步

下一步首先执行：

当前任务已完成。后续如需真实生成验收，应在有明确测试素材和 GPU 时间预算时，开启 NSFW 后提交一条低分辨率 Ref2VA 任务，并核对日志中的 `nsfw_lora`。

## 当前 TODO

- [x] 核对项目规则、Git 状态和现有模型加载链路。
- [x] 核对目标仓库最新 revision、模型类型、文件大小和使用要求。
- [x] 实现后端设置读取、工作流注入、节点校验与任务状态冻结。
- [x] 实现控制面板 NSFW 开关，旧配置默认关闭。
- [x] 扩展下载脚本并通过国内镜像完成模型下载。
- [x] 增加专项回归测试并执行整体检查。
- [x] 更新说明、发布文件、提交并推送。

## 最近验证状态

- 静态检查：Python `py_compile`、Node `--check`、`cargo fmt --check`、`git diff --check` 通过
- 单元测试：Python 全量 93 项、Node 4 项、Rust 5 项通过；下载重试补丁后专项 10 项再次通过
- 编译：Tauri Release `0.3.0` 构建成功
- 运行测试：镜像下载、断点续传、大小/SHA-256 校验与重复运行跳过通过；控制面板桌面/窄屏及开关交互通过；未执行 GPU 视频生成
- 最近功能 commit：`393739b feat: add optional AfterMidnight NSFW model`

---

## 任务目标

下载并集成 Hugging Face `SexGod1979/AfterMidnight-MiniMax-H3-NSFW` 最新模型，在控制面板设置中增加默认关闭的 NSFW 开关；开启后，新提交的 Ref2VA 任务自动加载该 LoRA，关闭后完全沿用现有工作流。下载必须优先使用国内镜像，避免消耗代理流量。

## 当前项目现状

- 基础 H3 diffusion model、Turbo LoRA 和 SageAttention 已有动态工作流注入及模型存在性检查。
- 控制面板通过 `config/control-panel-settings.json` 原子保存设置；Python 后端在提交任务时读取配置。
- 任务数据库已持久化提交时 `acceleration_mode`，可沿用同一模式冻结 NSFW 状态。
- 目标模型是 Ref2VA LoRA，不应替换基础 diffusion checkpoint，也不应用于普通文生视频或首尾帧模式。
- 目标 v1.2 文件为约 1.11 GiB，镜像支持 Range 断点续传。

## 技术方案

- 在 `app/config.py` 增加模型名、revision、SHA-256 和严格布尔配置读取，缺字段时默认 `false`。
- `JobManager.create` 在提交时冻结 `nsfw_enabled`；只有 `req.mode == "references"` 时注入 LoRA，避免违反模型适用范围。
- 工作流在基础模型之后注入 NSFW LoRA；如同时启用 Turbo，则依次串接两个 LoRA，再接 SageAttention。NSFW 生效时使用 `Euler/Beta`，steps 保留所选加速方案原有规则。
- 扩展 prompt 校验和 ComfyUI object info 检查，确保设置开启时模型存在且连接到主采样链路。
- SQLite 增量增加 `nsfw_enabled` 字段，旧记录保留未知，队列任务不受后续开关变化影响。
- 控制面板使用 checkbox/toggle，保存后立即影响新提交任务，无需重启后端；显示仅适用于多参考素材模式。
- 下载脚本只使用 `hf-mirror.com` 的固定 revision 下载 v1.2，并支持 `.part` 续传及 SHA-256 校验。

## 文件 / 模块清单

预计修改：

- `app/config.py`
- `app/h3_workflow.py`
- `app/acceleration.py`
- `app/comfy_client.py`
- `app/jobs.py`
- `app/job_store.py`
- `app/server.py`
- `control-panel/src/index.html`
- `control-panel/src/main.js`
- `control-panel/src-tauri/src/main.rs`
- `scripts/download_h3_models.py`
- `README.md`
- 相关测试与版本文件

新增：

- `tests/test_nsfw_model.py`

## 开发阶段

- [x] 阶段 1：现状与上游模型核对
- [x] 阶段 2：后端模型注入与状态持久化
- [x] 阶段 3：控制面板和下载集成
- [x] 阶段 4：集成测试、构建与交付

## 验收标准

- 旧配置和新安装默认 `nsfw_enabled=false`。
- 控制面板可以保存并恢复 NSFW 开关，关闭时工作流与当前行为一致。
- 开启后，Ref2VA 新任务注入准确的 v1.2 LoRA，strength 为 1.0，并使用 `Euler/Beta`。
- 普通文生视频和首尾帧任务不错误加载 Ref2VA 专用 LoRA。
- Turbo/SageAttention 与 NSFW 组合时模型链路连续，所需模型缺失会在 GPU 采样前明确失败。
- 排队任务保留提交时的 NSFW 状态，任务 API/数据库可追溯。
- 模型通过国内镜像下载到正确目录，大小和 SHA-256 校验通过。
- Python、Node、Rust 相关测试与 Release 构建通过；必要时完成 ComfyUI object info 运行检查。

## 已完成内容

- 完成目标仓库、最新文件和模型卡使用约束核对。
- 确认现有动态 LoRA、设置原子保存和任务持久化能力可复用。

## 当前关键修改

- `app/config.py`、`h3_workflow.py`、`acceleration.py`、`comfy_client.py`、`jobs.py`、`job_store.py`：新增默认关闭配置、Ref2VA LoRA 注入、链路/文件校验和任务追溯。
- `control-panel`：新增 NSFW toggle，版本升级为 `0.3.0`，小视口设置弹层支持内部滚动。
- `scripts/download_h3_models.py`：固定国内镜像 revision、断点续传、自动重连、大小和 SHA-256 校验。
- `tests/test_nsfw_model.py`：覆盖配置、工作流、模型发现、队列冻结、数据库迁移和镜像约束。

## 已知问题

- 目标 LoRA 只支持 Ref2VA，开关开启时对其他生成模式保持不加载，并已在界面说明该限制。
- 当前 7860/8188 未运行，未启动 GPU 后端和执行真实视频生成；结构、模型文件与 prompt 级验证已完成。

## 开发日志

- 2026-09-09：确认镜像 API、revision、v1.2 文件与 Ref2VA/Euler/Beta 要求，启动开发。
- 2026-09-09：完成后端、控制面板、下载器、测试和 Release 构建；镜像首次连接在 45% 中断，增加自动重连后从 `.part` 续传成功并通过哈希校验。
- 2026-09-09：发布 `0.3.0` 版本化与稳定入口，创建 `backup/v048-nsfw-model-toggle`，功能提交为 `393739b`。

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
