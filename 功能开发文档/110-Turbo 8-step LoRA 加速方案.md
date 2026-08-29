# Turbo 8-step LoRA 加速方案

状态：已完成
当前阶段：5/5
最后更新：2026-08-29

## 当前状态

已完成三种加速模式接入：标准、SageAttention、Turbo 8-step LoRA。控制面板设置下拉与 Python API 生成链路共用 `acceleration_mode` 配置；Turbo LoRA 已下载到本机 ComfyUI 模型目录并完成哈希校验。

## 下一步

任务已完成；如需实际生成验证，选择 Turbo 后重启控制面板并提交一个低分辨率 2 秒任务。

## 当前 TODO

- [x] 配置层新增加速模式及旧配置迁移
- [x] API 工作流注入 Turbo 8-step LoRA
- [x] Sage/Turbo 下拉选择与画布自动加载
- [x] Turbo LoRA 模型下载与节点可用性检查
- [x] 测试、文档和 Git 提交

## 最近验证状态

- 静态检查：`compileall`、`node --check`、`git diff --check` 通过
- 单元测试：Python 62 项通过；Rust 4 项通过
- 编译：`npm run build` 通过，Tauri 0.2.21 Release 成功
- 运行测试：未执行真实 GPU 生成（需用户选择方案后运行）
- 最近 Git commit：`8e22e36 feat: add Turbo 8-step LoRA acceleration mode`

---

## 任务目标

在不改变现有 `/api/generate` 与 `/api/generate-upload` 调用方式的前提下，增加 Turbo 8-step LoRA 加速方案；控制面板设置页用下拉选项统一选择标准、SageAttention 或 Turbo 8-step，点击启动/打开画布后自动加载对应节点方案；API 提交任务根据当前方案自动生成对应 ComfyUI prompt。

## 技术方案

- 统一配置键为 `acceleration_mode`，值为 `standard`、`sage_attention`、`turbo_8step`。
- 读取环境变量 `MINIMAX_ACCELERATION_MODE` 优先；旧 `MINIMAX_SAGE_ATTENTION_ENABLED` 和 `sage_attention_enabled` 自动映射，保持历史部署兼容。
- Turbo 使用 ComfyUI 内置 `LoraLoaderModelOnly`，LoRA 文件为 `minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors`，连接在 `UNETLoader` 与 `BasicGuider` 之间；采样器改为 `euler`，scheduler 改为 `beta`，steps 固定为 8。
- SageAttention 与 Turbo 互斥：Turbo 只注入 LoRA；Sage 只注入 Sage 节点；Standard 不注入加速节点。
- 画布工作流生成器输出三套 JSON，扩展通过 URL 参数载入对应工作流；API 生成不依赖画布加载。
- `ComfyClient` 在启动/提交前按当前模式检查所需节点与 Turbo LoRA 文件，缺失时给出明确错误。
- 本机 Turbo LoRA：`vendor/ComfyUI/models/loras/minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors`，大小 1,956,193,000 bytes，SHA-256 `2339ACDF19BFE123F46B971EA35D367A84ADB85DE43627E1ECEAFA5A5B2B111E`（模型目录按项目规则被 Git 忽略）。

## 验收标准

- 设置页可选择三种模式，设置持久化并兼容旧配置。
- 选择 Turbo 后，API 生成 prompt 含 `LoraLoaderModelOnly`、正确 LoRA 文件、8 steps、Euler、Beta。
- 选择 Sage/Standard 后，API prompt 保持现有行为且不出现 Turbo 节点。
- 点击打开画布可自动载入对应模式；Turbo 工作流包含 LoRA 节点。
- 旧 API 请求格式无需增加字段即可使用当前选择的加速方案。
- Python 测试、Rust 测试、前端构建通过。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]
