[CODEX_LONG_TASK_CONTINUE_V3]

# FastH3 VSA 加速集成

- 当前状态：实现及验收完成。新增 FastH3 VSA 四步方案、严格权重校验、切换方案自动安全重启、首页等待/重启/失败提示；真实 GPU 出片、速度对照及成片解码检查通过。
- 下一步：本任务无必需未完成项。代码在独立工作树 `D:/data/codex/work/h3-vsa/minimax`；共享 `G:/app/minimax` 源码未合并，保留其他开发中的改动。后续应用发布仍须走既有构建和发布脚本。
- 最近验证：组合回归 105 passed、684 subtests passed；排除 1 个既有过期 OOM 测试。国内源修改后 VSA+发布契约 29 passed，JS 6 passed，cargo check 通过。真实模型 SHA-256 与 50 层 gates 均通过，VSA 200 次内核调用、0 dense 回退、0 错误，成片完整解码成功。
- Git：分支 `feat/h3-vsa`，起点 `619993b`；实现 `ec945a8`，国内源与提示修正 `53aed48`，验收记录随最后本地提交保存。2026-10-22 当日首次检查已将 `ec945a8` push 到明确的 origin 同名分支，之后按规则仅本地提交。
- 限制：当前 FastH3 预览仅支持文生音视频；拒绝首尾帧、多参考、深度控制和额外 LoRA。未构建或发布应用升级包，正式版本保持 0.4.149。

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
