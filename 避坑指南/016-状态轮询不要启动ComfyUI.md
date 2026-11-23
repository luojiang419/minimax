# 016-状态轮询不要启动ComfyUI

## 问题现象
- 生成几条视频后，后续任务长时间没有结果。
- `logs/comfyui.log` 大量出现：
  - `Could not acquire lock on database ... comfyui.db`
  - `Port 8188 is already in use`
- 页面和控制面板仍能轮询 `/api/status` 或 `/api/jobs`，但用户感觉“生成卡死”。

## 根因
- 状态接口以前会调用 `ensure_running()`。
- 当 ComfyUI 正在加载模型或执行长 prompt 时，`/system_stats` 可能短时间无响应。
- 状态轮询误判后端未启动，继续尝试启动新的 ComfyUI。
- 新进程抢同一个 `8188` 端口和 `comfyui.db`，于是产生端口占用和数据库锁错误。

## 避免方式
- `/api/status` 必须是无副作用探测，不允许启动模型后端。
- 只有真实生成路径可以调用 `ensure_running()`。
- 启动 ComfyUI 前先检查 `8188` 是否已占用；如果占用但未响应，应等待或报“端口被占用但未响应”，不要直接启动第二个进程。
- 长任务不要仅凭 20-40 分钟无结果就判失败；先看 GPU 占用和 `logs/comfyui.log` 是否仍有采样进度。

## 本次修复
- 新增 `ComfyClient.probe()` 只检测不启动。
- `JobManager.status_summary()` 改用 `probe()`。
- `ensure_running()` 增加 8188 端口占用等待保护。
- 前端展示 `wait_seconds`、`run_seconds` 和长耗时软告警。
