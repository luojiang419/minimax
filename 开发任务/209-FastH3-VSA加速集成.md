[CODEX_LONG_TASK_CONTINUE_V3]

# FastH3 VSA 加速集成

- 当前状态：工作流、模型校验、桌面/Web 下拉入口、异步安全重启和首页提示已实现；继续隔离分支 `feat/h3-vsa`（目录 `D:/data/codex/work/h3-vsa/minimax`，起点 `619993b`），共享工作区未修改。
- 下一步：等待专用权重续传及 SHA-256 校验，完成 5 秒 608×352 标准 12 步与 VSA 四步的真实 GPU 对照；核验 VSA 内核日志与音视频流；完成依赖公开校验和 Git 交付。
- TODO：真实生成与速度结果；依赖公开发布校验；最终 UI 截图；Git 提交。
- 最近验证：69 个回归和 16 个子测试已通过；两项发布测试随 VSA 完整快照约束更新后，发布契约+VSA 测试 28 passed；新增 JS 状态测试 2 passed；`cargo check` 通过。真实网页已验证 VSA 下拉项、选择后等待切换提示，以及 ComfyUI 新进程就绪；运行服务 `8786`/后端 `8288`，Kitchen 0.2.39，ComfyUI 0.33.4。
- Git：当天同步标记已存在，不自动 fetch/pull/push；本次代码在独立 feature branch 提交。

## 实施约束与验收

VSA 单独标为实验文生音视频预览，固定四步和匹配的 FastH3 VSA 权重/调度。拒绝首尾帧、多参考、深度控制和额外 LoRA；不得失败后静默回退并谎称 VSA 生效。依赖通过既有构建/发布检查，生成完整节点与后端快照，不在升级包内夹带权重或运行时。已有生成模式保持回归兼容。

参考：FastVideo 官方模型卡 `FastVideo/FastVideo-FastH3-4-step-Preview-v1-VSA-DataFree`；ComfyUI-FastH3-VSA 固定提交 `c1798183d89f7143d021c16507e4bb7ac0b3decc`。本轮计划使用官方 Kitchen 0.2.39 Windows CPython 3.12 wheel，须以实际符号/内核自检为准，不能只看版本号。

作者 V1.7 的公开发布标题（`https://www.bilibili.com/video/BV13Qem6kEpn/`）明确 VSA 和 Fast H3 支持，但没有公开具体软件内核代码；这里采用公开可审计的同类 FastH3 learned VSA 技术路径，不宣称已复现其私有实现或其 30% 性能数字。真实耗时以本机日志为准。

## 运行与恢复

模型在 `D:/data/codex/runtime/h3-vsa/ComfyUI/models/diffusion_models`；为解决大 Range 首字节停滞，已停掉原下载进程，改用 `.tmp/download_vsa_small.py`，复用同目录 `vsa-verified-parts` 的已完成 128MB 段并以 `vsa-16m-parts` 补齐剩余 16MB 段；最终校验整文件 SHA-256 后才原子改名。独立验证 Web 使用原虚拟环境，仅通过 `extra_model_paths.yaml` 只读复用 G 盘已有标准模型，没有修改原服务的设置或模型。

`scripts/validate_h3_vsa.py --api http://127.0.0.1:8786 --duration 5 --output outputs/vsa-validation-20261021` 正在做标准对照；结果逐阶段保存，VSA 模型就绪后继续下一项，结束恢复该独立服务的原设置。不要将提交任务或节点注册当成真实出片。

完整依赖包位于 `D:/data/codex/runtime/h3-vsa/dependencies-v2`；`h3-dependencies.json` 与 `qwen21-dependencies.json` 使用同一完整 VSA 快照，避免图片兼容层把 Kitchen 和 gate 支持退回旧版。尚未发布应用升级包，不递增正式版本。

## 本轮已验证证据

- 标准 12 步真实生成任务 `d13ef3a2-7eea-4621-a0ec-e2a965ad2443`：运行 249.295 秒，采样节点日志 179.85 秒；成片含 H.264 视频与音频，抽帧为正常海面帆船。结果和 ffprobe 保存 `outputs/vsa-validation-20261021/`。
- 初次完整快照恢复发现原依赖未包含 KJ SageAttention 注册节点，已将 KJNodes 加入完整快照，依赖版本改为 `20261021-vsa-2`。新快照从 0.20.0 缺插件环境恢复，真实启动后六类必需节点全部注册，第二次依赖检查禁止联网仍通过。
- 最新验证脚本已加 URL 编码以下载中文文件名成片，使用 `--resume` 仅复用 API 确认完成的同参数任务；VSA 项目前正等待专用模型。

- 首页重启截图已保存 `outputs/vsa-validation-20261021/restarting-home.png`；观察到“ComfyUI 重启中”和“正在重启 ComfyUI 以应用加速方案，请稍候”，Web 状态请求全程在线。
- 新增提交保护：重启切换期间拒绝新视频提交，避免新方案抢在重启前执行；原队列继续完成。
- 扩大回归发现 `tests/test_h3_oom_retry.py::test_depth_generation_retries_same_job_with_smaller_chunks` 是既有失效断言：HEAD 代码已明确遇 OOM 不自动降档或重试，测试仍要求重试两次；本轮不改变该既有行为。该文件手工构造 manager 的另一 fixture 已补齐本轮新增的 `_comfy.startup_status` 依赖。
