[CODEX_LONG_TASK_CONTINUE_V3]

# Moody Krea V9 下载与工作流补齐

- 当前状态：已完成。V9.1 INT8 已下载并匹配官方 SHA-256；已登记并设为默认图片工作流。正式工作台不指定 workflow_id 的真实出图通过；旧模型及旧工作流全部保留，删除未执行。
- 下一步：直接使用默认图片工作流创作；旧版本保留为可手动切换的选项。
- TODO：本次范围无剩余项。
- 最近验证：默认路由、任务快照和 ComfyUI 节点均指向 V9.1；512×640 PNG 成功，实际执行 66.29 秒，已查看成图。设置下拉为 V9.1“可用”；39 个归档模型文件均存在且大小一致。
- branch/commit：feat/batch-version-production；每日同步标记 2026-10-31，仅本地交付本任务文件，不推送。
- 范围：用户最新明确撤销删除命令，所有旧模型及工作流保留；完成后设 V9.1 为默认图片工作流。复用 F:/models 及现有配套，不重复下载不同精度，不再次购买，不覆盖原图。

## 已核对来源

- 已购下载：模型 2731187，版本 3427699，文件 3322982，SHA-256 `1a69116e8cc2c8ba4997e3ae5f006ae4f4f1dd754e06b2fdd23ac6b8fcdcdf9d`。与 BF16/FP8 分支中的 INT8 文件 SHA 相同，保留一个版本即可；FP8 入口仍返回 Early Access，无需追加购买。
- 目标 F:/models/diffusion_models/krea2/Moody-Krea2-Mix-V9.1_int8_convrot.safetensors；独立脚本与进度在 F:/models/_downloads/download_krea_v9.py、krea-v9-status.json。
- 作者 V5 原图：版本 3428557、文件 3323983，F:/models/workflows/krea/moodyKrea2Simple_v50.json，166,663 字节，SHA-256 `e762b17f523f37acb3df0cf85bbc604d4a19f78b329375bf0ad4b32caccc3ae2`。只归档原图，不把原图所有可选修复支线等同于工作台已适配。
- 工作台将新增 V9.1 命名组合，使用现有已实测的 Krea 多阶段模板，复用编码器、VAE、ClearReality 和扩展环境。登记脚本 F:/models/_downloads/register_krea_v9_workflow.py；正式出图脚本 outputs/krea-v9-validation/validate_purchased.py。
- 验证采用不显式指定 workflow_id 的正式图片 API 请求，确认默认路由确实选择 V9.1，且执行快照及后端模型节点引用 V9 文件。

## 交付与验证

- 工作流：`custom-417ade674c95473f99828529541b10f9`，显示名“Moody Krea2 V9.1 联名版 · INT8 ConvRot”；8 steps、CFG 1，使用已验证 Krea 多阶段链路，编码器/VAE/ClearReality 原位置复用。
- 模型文件头确认 `target_format=int8_convrot`。统一资源清单更新为 73 文件、39 权重、110.92 GiB；V9 已从待补齐列表移除，剩余两项无关付费资源仍保持未购买。
- 正式任务 `6ff3b007353f4ff99db2f297449334a7`，ComfyUI prompt `053502b3-17c7-45a7-813b-8fc567a42158`，执行历史 success。测试请求没有指定模型或工作流，证明默认 V9 路由生效；最终节点引用 `Moody-Krea2-Mix-V9.1_int8_convrot.safetensors`。
- 凭据：`outputs/krea-v9-validation/result.json`、`history.json`、`V9.1-样例-1.png`、`settings-v9.jpg`；登记回执 `F:/models/_downloads/krea-v9-workflow-registration.json`。
- 设置页实际读取的默认值为新工作流 ID；V7/V8SE 的旧选项仍为“可用”。未修改生产应用源码、未构建或发布安装包；仅本机资源、工作流配置与验证记录变化。
- 作者 Simple V5 JSON 为原图归档；工作台 V9 使用现有已实测链路，本次不声称 V5 所有可选支线和完整分辨率均已适配或实测。
