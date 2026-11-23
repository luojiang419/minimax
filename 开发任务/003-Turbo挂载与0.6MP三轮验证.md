# Turbo 挂载与 0.6MP 三轮验证

状态：三轮验证完成
当前阶段：3/3
最后更新：2026-09-07

## 当前状态

用户要求确认挂载 Turbo LoRA 后，生成 0.6MP、5 秒、16:9 视频，连续验证三轮。沿用当前讨论的 Turbo + Sage 组合模式，使用文生视频、同一提示词、三个固定 seed。

三轮全部成功（296.256 秒、256.182 秒、251.146 秒），平均 267.861 秒。每轮实际队列 prompt 与 ComfyUI history 均核对 LoRA → Sage → BasicGuider；测试日志共三次记录 MiniMaxH3 挂载 208 个补丁，没有报错或 LoRA 未加载告警。三条视频尺寸/124 帧/完整解码检查均通过，中间帧均为正常帆船画面。原 Sage 设置已恢复，测试进程正常退出，Web 队列为空。

LoRA SHA-256 与历史下载校验值一致：2339acdf19bfe123f46b971ea35d367a84adb85de43627e1eceafa5a5b2b111e。

任务 ID：ac3fe279-14b4-42e0-9338-0c675f88c551、6919ed20-fbf6-434f-8abc-e12e264d43fc、97cf5d8b-cbfa-4e5a-b8e5-4ae76b9a4a32。Seed：9076101、9076102、9076103。

## 下一步

用户要求的三轮验证已完成，无需再次提交。若后续继续排查历史故障，应使用原失败任务的 15 秒/参考素材参数另做对照，不能将本次 5 秒文生视频结果外推为所有参数均稳定。

## 当前 TODO

- [x] 检查代码、Git、当前设置及服务队列。
- [x] 三轮分别确认实际提交链路包含 LoRA 与 Sage。
- [x] 三轮真实 GPU 生成获得明确终态。
- [x] 验证输出视频并记录结果。
- [x] 更新文档；Git 提交与推送状态见该分支历史及最终汇报。

## 最近验证状态

- 静态检查：测试驱动脚本 py_compile 通过；未修改产品代码。
- 单元测试：本任务为真实 GPU 验证，无算法修改。
- 编译：无需构建控制面板。
- 运行测试：三轮 ComfyUI history 均为 success/completed=true；ffprobe 尺寸、帧数、时长验证通过；三条 ffmpeg -xerror 完整解码返回 0；三个中间帧均已查看。
- 分支：test/turbo-lora-06mp-validation。

## 任务目标与方案

- 方案：turbo_8step_sage；LoRA strength=1.0；Euler / Beta / 8 steps。
- LoRA：minimax_h3_fl2v_turbo_8step_v1.0_comfyui_bf16.safetensors。
- 尺寸：项目“0.6MP 16:9”预设为 1056×608，并非数学上精确的 16:9。
- 请求时长：5 秒；H3 帧对齐规则将得到 124 帧，24 FPS 下约 5.167 秒。
- 通过控制面板共享配置临时选择组合模式，提交后恢复原 Sage 配置；JobManager 在提交时已固定每条任务的 prompt。
- 三条任务由 Web 单线程执行器串行执行，不在每轮之间人为重启后端。
- 提交前确认队列为空，禁止中断用户已有任务。
- 实际提示词：A cinematic wide shot of a small red sailboat gliding slowly across a calm lake at sunrise. Gentle ripples trail behind the boat. Soft golden light reflects on the water, distant green mountains, a slow steady camera pan following the boat. Natural water sounds and a gentle breeze, no speech, no text.

## 验收标准

每轮都必须记录实际 LoRA → Sage → BasicGuider 连接、正确 LoRA 名称和强度、Euler/Beta/8 步，以及明确的任务终态。成功轮次须有可解码的 1056×608 视频、预期帧数/时长。失败轮次如实记录，不以单测通过代替生成成功。

## 文件与证据

- 本文：统一维护测试状态与最终结果。
- outputs/turbo_validation_20260907/：请求、队列 prompt、history、日志片段与视频检查结果（Git 忽略）。
- .tmp/：本次测试驱动脚本（Git 忽略）。

## 已知问题

历史日志证明某条组合模式任务挂载 208 个补丁后在 0/8 阶段 OOM；另外的 8 步任务也有 0 patches 记录，不能仅凭步数推断模式。本次以实际 prompt 和运行日志联合验证。

## 实测结果

| 轮次 | Seed | 运行耗时 | 实际 LoRA/Sage | 视频验证 | 结果 |
|---|---:|---:|---|---|---|
| 1 | 9076101 | 296.256 秒 | 队列与 history 均核对通过，208 patches | 1056×608，124 帧，5.167 秒；完整解码通过 | done |
| 2 | 9076102 | 256.182 秒 | 队列与 history 均核对通过，208 patches | 1056×608，124 帧，5.167 秒；完整解码通过 | done |
| 3 | 9076103 | 251.146 秒 | 队列与 history 均核对通过，208 patches | 1056×608，124 帧，5.167 秒；完整解码通过 | done |

第一轮 ComfyUI prompt_id：41e2accc-7182-4195-9f5d-12c47270aa52；输出：outputs/web/41e2accc-7182-4195-9f5d-12c47270aa52.mp4。

第二轮 ComfyUI prompt_id：79326733-a893-499e-88fb-0d24e88406dd；输出：outputs/web/79326733-a893-499e-88fb-0d24e88406dd.mp4。

第三轮 ComfyUI prompt_id：7f2d1573-a215-4ae1-944b-dbbf90c8342f；输出：outputs/web/7f2d1573-a215-4ae1-944b-dbbf90c8342f.mp4。

运行耗时来自 Web Job elapsed_seconds，不含排队时间。平均 267.861 秒，约 4 分 28 秒。显存每 30 秒采样一次，观测最大值为 11710 MiB，不能当作精确瞬时峰值。

## 结论与限制

- 已验证本机 RTX 4070 Ti SUPER 16GB 上，正确挂载 Turbo LoRA + Sage 后，0.6MP、5 秒文生视频可连续三轮生成成功。
- 本次未修改产品代码，使用已有 LoRA 文件、现有 API 和工作流；不能表述为修复了某个 LoRA 加载代码缺陷。
- 本次未做相同参数的 Sage-only 对照，不能据此给出 Turbo 相对 Sage 的加速倍率。
- 8 steps 本身不证明 Turbo 生效；VAE/文本编码器的 0 patches 也不代表 H3 主模型未加载 LoRA。应联合检查主模型日志、实际连接和 LoRA 文件。
- 本次没有复现此前 15 秒/多参考图故障，因此不能认定历史失败全部由 LoRA 未挂载引起。

## 开发日志

- 2026-09-07：校验模型哈希并通过现有 API 提交三轮；实际队列确认组合模式，恢复原 Sage 默认设置。
- 2026-09-07：三轮真实 GPU 生成成功，逐条核对 history、ffprobe、完整解码与抽帧；完成测试记录。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]

读取本任务文档，检查 Git 和 outputs/turbo_validation_20260907/summary.json，先确认现有测试进程与任务状态，避免重复提交 GPU 任务。
