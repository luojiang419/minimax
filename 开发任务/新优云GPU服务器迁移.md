# 新优云 GPU 服务器迁移与运行修复

状态：已完成
当前阶段：5/5
最后更新：2026-08-30

## 当前状态

新服务器 `117.50.176.203:7866` 已部署 MiniMax H3 Web/API。SageAttention 已启用，Turbo/8 步路径被环境变量强制禁用。首次测试发现 Web 单线程执行器被后端重启后遗留的孤儿任务占用，已加入 ComfyUI prompt 丢失看门狗并完成真实 GPU 生成验证。

## 下一步

当前任务已完成。继续使用 `http://117.50.176.203:7866/`；如需进一步优化，可另行做同参数 SageAttention 基准测试。

## 当前 TODO

- [x] 盘点新服务器环境和现有 ComfyUI。
- [x] 确认模型文件、H3 节点和 SageAttention 可用性。
- [x] 部署 Web/API，保持 API 路由和字段不变。
- [x] 仅启用 SageAttention，禁止 Turbo/8 步加速。
- [x] 修复 ComfyUI prompt 丢失导致 Web 执行器永久阻塞的问题。
- [x] 配置 Supervisor 自启动与公网 7866。
- [x] 完成真实 GPU 推理、输出和重启后健康验证。
- [x] 更新任务文档、Git commit、备份和避坑记录。

## 最近验证状态

- Git：`main`，本任务修复已提交。
- 本地测试：65 项通过。
- 远端：Web ready=true；`acceleration_mode=sage_attention`；Sage enabled/ready=true；队列 0/0。
- 真实任务：`a132fc26-0ac8-47e6-8c93-95be0aeac2a4` 完成，耗时 65.80 秒；监测到 GPU 100%、47.1GB 显存。
- ComfyUI history：该任务 `sage=true`、`turbo=false`，输出 `/outputs/6909bb4f-6f7b-4dcf-9b27-5617b7a1ae05.mp4`。

---

## 任务目标

在新优云 GPU 服务器部署与本地体验和 API 完全一致的 MiniMax H3 Web；调用方只替换 IP 即可接入。仅使用 SageAttention，不启用 8 步加速。

## 当前项目现状

- 新服务器已有 `/workspace/ComfyUI`、MiniMax H3 原生节点、`PathchSageAttentionKJ` 和完整模型路径映射。
- ComfyUI 使用 `/usr/local/miniconda3/envs/py312/bin/python3.12`；系统 `/usr/bin/python3` 不含 Torch，不能混用。
- 新服务器 DNS 无法访问 PyPI，但镜像已有 Torch/Sage；Web 运行依赖需离线 wheel 安装。

## 技术方案

- 复用 `app/`、`web/`、云端启动脚本和 Supervisor 配置；ComfyUI 后端连接 `127.0.0.1:8188`。
- Web/API 监听 `0.0.0.0:7866`，保持旧公网 API 端口。
- Supervisor 持久设置 `MINIMAX_SAGE_ATTENTION_ENABLED=true`、`MINIMAX_ACCELERATION_MODE=sage_attention`。
- `ComfyClient.run_prompt` 轮询时检查 prompt 是否仍在 queue/history；丢失超过容错时间立即失败，释放单线程执行器，不再等待 7200 秒。

## 文件 / 模块清单

- 修改：`app/comfy_client.py`、`scripts/start_web_cloud.sh`、`deploy/minimax-h3-web.supervisor.conf`、`tests/test_cloud_sage_startup.py`。
- 新增：`tests/test_comfy_prompt_watchdog.py`、本任务文档、`backup/v049-new-cloud-watchdog/`、`避坑指南/055-新服务器孤儿任务阻塞执行器.md`。
- 远端：`/workspace/minimax-h3-web`、`/etc/supervisor/conf.d/minimax-h3-web.conf`。

## 验收标准

1. 新公网首页和 API 可访问。
2. `/api/config`、生成、上传、Job 轮询、取消、下载等原接口保持可用。
3. SageAttention enabled/ready=true，ComfyUI 注册 `PathchSageAttentionKJ`。
4. API prompt 包含 Sage 节点，`BasicGuider` 连接节点 7；不存在 Turbo LoRA 节点。
5. 真实生成 GPU 有占用并返回可播放视频。
6. Web/ComfyUI 重启后服务恢复，孤儿任务不再永久阻塞新任务。

## 已完成内容

- 盘点并复用新服务器 H3 模型，离线安装 FastAPI 0.116.1、Uvicorn 0.35.0、python-multipart 0.0.20、psutil 7.2.2。
- 完成公网端口 7866 部署与 Supervisor 自启动；保持原 API 契约。
- 强制 SageAttention 模式，排除 4/8 步 Turbo LoRA。
- 定位并修复“Web running、Comfy 队列为空、GPU 0%”的执行器阻塞根因。
- 真实 API 任务进入 Comfy queue、GPU 达到 100%，65.80 秒完成并输出 H.264/AAC 视频。
- ComfyUI history 明确验证 Sage 节点存在、Turbo 节点不存在。
- 按用户要求重启 ComfyUI 后，8188、Web、Sage 节点均恢复；失效测试任务已标记 canceled。

## 当前关键修改

- `app/comfy_client.py`：新增 prompt 丢失看门狗，短时间内既不在队列也不在 history 时抛出明确错误。
- `scripts/start_web_cloud.sh`：默认 SageAttention 且默认 `sage_attention` 模式。
- Supervisor：持久注入 Sage 模式和远端运行路径/7866 端口。
- `tests/test_comfy_prompt_watchdog.py`：覆盖丢失 prompt 不得等待两小时。

## 已知问题

- 远端镜像原生 ComfyUI 工作台仍保留 Turbo/BlockCache 节点；本项目 Web/API 环境变量和动态 prompt 不会使用它们。
- 本次验证使用 1 秒/4 步最小任务，已确认 GPU 真正运行；未额外提交高分辨率长任务以节省 GPU 资源。

## 开发日志

- 2026-08-30：盘点新服务器和模型路径，完成 Web/API 首次部署。
- 2026-08-30：处理离线 Python 依赖并固定公网 7866。
- 2026-08-30：发现孤儿任务阻塞执行器，加入看门狗并部署。
- 2026-08-30：真实 API 生成完成，GPU 100%；重启 ComfyUI 后状态恢复。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]

当前任务已完成；若后续继续，先阅读本任务文档并检查远端状态，不重复部署。
