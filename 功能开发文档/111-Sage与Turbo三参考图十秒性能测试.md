# Sage 与 Turbo 三参考图十秒性能测试

状态：已完成（含组合模式验证）
当前阶段：4/4
最后更新：2026-08-29

## 当前状态

已使用同一提示词、同一分辨率（608x352）、10 秒、3 张参考图，按方案串行完成 SageAttention 与 Turbo 8-step LoRA 各 3 条稳定样本。所有 6 个视频均生成成功，`ffprobe` 核验视频时长为 10.125 秒。

首次 Sage 冷启动额外观察到一次 2758.21 秒（约 45 分 58 秒）的模型/attention 初始化；该次任务被中断后未作为稳定平均值，单独记录为冷启动异常样本。

## 下一步

1. ~~启动当前代码版本的 Web/ComfyUI 服务。~~
2. ~~通过 `/api/generate-upload` 以三参考图、10 秒、固定分辨率和固定 seed 各提交 3 个 Sage、3 个 Turbo 任务。~~
3. ~~轮询任务并记录排队、运行、总耗时、输出文件与失败原因，生成对比表。~~

## 测试约束

- 两种方案：`sage_attention`、`turbo_8step`
- 每种方案 3 条任务，共 6 条
- 每条：3 张参考图、10 秒、相同提示词、相同分辨率
- 为避免两组互相竞争显存，按方案分组串行执行

## 验收标准

- 6 个任务都有明确终态和真实时间数据，或记录失败原因。
- 输出对比包含单条运行时长、平均值、最短/最长、Turbo 相对 Sage 的加速比例。

## 实测结果（稳定样本）

测试参考图：`outputs/test_multi_refs/ref_1_red_circle.png`、`outputs/test_multi_refs/ref_2_blue_square.png`、`outputs/test_multi_refs/ref_3_green_triangle.png`。

| 方案 | 样本 | Seed | 实际 steps | 排队 | 运行/总耗时 | 输出 |
|---|---:|---:|---:|---:|---:|---|
| SageAttention | 1 | 9301 | 12 | 0 s | 250.916 s | `/outputs/ff35f0a0-0216-4c27-bef1-dfed3499d85f.mp4` |
| SageAttention | 2 | 9302 | 12 | 0 s | 255.879 s | `/outputs/6739e9ea-6262-4f3a-bcd4-187aebce8d8b.mp4` |
| SageAttention | 3 | 9303 | 12 | 0 s | 255.774 s | `/outputs/5b961645-6f7c-40cc-8c30-ce63661589c8.mp4` |
| Turbo 8-step LoRA | 1 | 9201 | 8 | 0 s | 245.911 s | `/outputs/cdebd272-682b-4e58-a07f-116693efcbef.mp4` |
| Turbo 8-step LoRA | 2 | 9202 | 8 | 0 s | 231.007 s | `/outputs/7272364e-1be9-4f61-b346-65b39291fea7.mp4` |
| Turbo 8-step LoRA | 3 | 9203 | 8 | 0 s | 230.710 s | `/outputs/5646a7ee-3f0a-499d-a6d5-22da73103922.mp4` |

稳定样本统计：

- SageAttention：平均 254.190 s，最短 250.916 s，最长 255.879 s。
- Turbo 8-step LoRA：平均 235.876 s，最短 230.710 s，最长 245.911 s。
- Turbo 相对 Sage 平均耗时减少 18.314 s，约快 7.20%（Sage/Turbo = 1.078x）。
- 首次 Sage 冷启动样本：2758.206 s（约 45 分 58 秒），不纳入稳定平均值；该次之后 Sage kernel 缓存生效，后续样本回落到约 251–256 秒。

## 任务记录

- Sage 稳定样本 job：`08b95719-1883-4abe-90a4-f1d57b37fddb`、`a7523828-d9a8-4419-b80d-909fbe984dee`、`3b02d168-6456-41a4-b60a-adba58b47771`。
- Turbo 稳定样本 job：`b7ff58ea-9ecb-4067-9b48-3df780fddcbc`、`66cf2256-7a4b-4f2a-9bcb-67b18584f305`、`8174a1a5-b4cd-4179-ba99-41f2e7245e7e`。
- 冷启动观察 job：`0b209889-6b37-4977-ae4f-b1764ec3444d`，Comfy 日志最终显示节点执行约 2822.89 s；API 任务已取消，未计入稳定样本。

## Turbo + SageAttention 组合模式验证

新增模式 `turbo_8step_sage`，工作流链路为 `UNETLoader → LoraLoaderModelOnly → PathchSageAttentionKJ → BasicGuider`，并自动使用 8 steps。启动检查确认 Turbo LoRA 与 SageAttention 节点均可用。

| 样本 | Seed | 实际 steps | 运行时长 | 终态 | 输出 |
|---:|---:|---:|---:|---|---|
| 1 | 9401 | 8 | 225.931 s | done | `/outputs/a3e053ab-c903-4e20-99bc-dc1126bebe9a.mp4` |
| 2 | 9402 | 8 | 519.735 s（轮询时） | canceled | 无；进度停在 2/8，GPU 满载且显存约 0.5GB |

组合模式第 1 条比 Turbo 8-step 三条稳定样本平均（235.876 s）快约 9.945 s，但第 2 条出现显存/内核调度停滞，暂不能判定组合模式稳定优于单独 Turbo。组合模式代码已通过 63 项 Python 回归测试、Node 检查和 Tauri 构建。

## 组合模式干净重试

为排除视觉解析误加载模型的影响，停止旧 Web/ComfyUI 进程后以 `MINIMAX_ACCELERATION_MODE=turbo_8step_sage` 全新启动，并确认启动检查只加载 H3 模型组件且两类加速节点均可用。相同参数下连续两条均成功：

| 样本 | Seed | 实际 steps | 运行时长 | 终态 | 输出 |
|---:|---:|---:|---:|---|---|
| 1 | 9501 | 8 | 235.760 s | done | `/outputs/486d8cfe-ad44-4f1c-86fd-41ed8ecc3460.mp4` |
| 2 | 9502 | 8 | 205.698 s | done | `/outputs/5c26dd07-6aa4-4069-be24-1cfc3e08ba77.mp4` |

重试平均 220.729 s（205.698–235.760 s），比 Turbo 8-step 三条稳定样本平均 235.876 s 快约 6.42%。两条样本仍存在约 30 秒波动，建议继续作为实验模式，不立即设为默认；此前卡顿更可能是显存临界/动态换入造成的偶发停滞，而非视觉解析模型误加载。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]
