# 032-状态检查不再误启动ComfyUI

生成时间：2026-08-06
当前模块：后端状态检查与 ComfyUI 启动保护

## 已完成内容
- 新增 `ComfyClient.probe()`：只检测 ComfyUI 状态，不启动新进程。
- `JobManager.status_summary()` 改为调用 `probe()`，避免页面或控制面板轮询 `/api/status` 时误触发 ComfyUI 启动。
- `ComfyClient.ensure_running()` 在启动前先检查 `8188` 端口是否已被占用：
  - 如果端口已占用，则等待已有服务恢复；
  - 超时后返回明确错误，不再直接启动第二个 ComfyUI。

## 当前修改到哪个模块
- 当前模块：后端 ComfyUI 客户端与任务状态汇总。
- 涉及文件：
  - `app/comfy_client.py`
  - `app/jobs.py`

## 具体修改的代码前后对比

### 状态接口启动行为
修改前：

```python
self._comfy.ensure_running()
ready = True
node_check = self._comfy.check_h3_nodes()
```

修改后：

```python
backend = self._comfy.probe()
ready = backend["ready"]
node_check = {"ok": False, "missing": [backend["message"]]}
if ready:
    node_check = self._comfy.check_h3_nodes()
```

### 启动前端口保护
修改前：

```python
if not (COMFY_DIR / "main.py").exists():
    raise ComfyError(...)
```

修改后：

```python
if _is_tcp_port_open(COMFY_HOST, COMFY_PORT):
    deadline = time.time() + 180
    while time.time() < deadline:
        if self._is_ready():
            return
        time.sleep(2)
    raise ComfyError("ComfyUI 端口已被占用但未响应，请确认 8188 端口上的后端是否卡住")
```

## 验证记录
- `python -m py_compile .\app\comfy_client.py .\app\jobs.py`：通过。
- 后端未运行时直接调用 `JobManager().status_summary()`：返回 `offline`，未启动 `7860/8188` 监听。

## 待办清单（未完成）
- [ ] 增加任务运行/排队诊断信息，让长时间等待能区分“排队”和“正在生成”。
- [ ] 增加超长任务软告警，超过阈值时前端给出明确提示。
- [ ] 全局验证 Web 服务启动、状态接口、提交任务路径是否正常。

## 下一步要做什么
- 进入模块2：在后端任务状态里增加 `wait_seconds`、`run_seconds`、当前阶段描述等字段，并让前端显示更准确的等待原因。
