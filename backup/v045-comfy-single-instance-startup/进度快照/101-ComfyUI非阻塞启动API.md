# 101 - ComfyUI 非阻塞启动 API

生成时间：2026-08-20

## 已完成内容

- `ComfyClient` 新增单线程后台启动执行器。
- `request_start()` 立即返回，进行中的重复请求复用同一启动尝试。
- 启动阶段细分为 `stopped`、`starting`、`checking_nodes`、`ready`、`failed`。
- 后台异常转为状态数据，不再占用控制面板 HTTP 连接 180-240 秒。
- `/api/status` 新增兼容字段 `backend_start`。
- 新增后台幂等、失败状态与 API 响应测试。

## 当前模块与修改文件

- `app/comfy_client.py`
- `app/jobs.py`
- `app/server.py`
- `tests/test_comfy_single_instance.py`
- `tests/test_backend_start_api.py`

## 代码前后对比

### 修改前

```python
@app.post("/api/comfy/start")
def start_comfy():
    return jobs.start_backend()  # 同步等待最多 180 秒
```

### 修改后

```python
def request_start(self):
    if self._startup_future is running:
        return current_state
    self._startup_future = self._startup_executor.submit(self._start_in_background)
    return starting_state

@app.post("/api/comfy/start")
def start_comfy():
    return jobs.request_backend_start()
```

## 验证结果

- 后台启动与 API 专项测试：8 项通过。
- `python -m unittest discover -s tests -v`：56 项通过，0 失败。
- Python 编译检查、Web JavaScript 语法检查通过。
- 本轮未启动真实 ComfyUI，未占用 GPU。

## 待办清单

- [ ] 控制面板消费 `backend_start` 阶段并立即恢复交互。
- [ ] 修复“打开画布”在后台尚未就绪时过早打开 8188。
- [ ] 缩短控制面板 240 秒 POST 超时。
- [ ] 版本递增、构建发布、源码备份与 GitHub 推送。

## 下一步

修改 Tauri 和前端，使启动按钮只等待 Web 与启动请求提交，阶段进度由轮询更新；画布仅在 ComfyUI 就绪后打开。

## 已知问题与恢复说明

- 旧控制面板仍会把“启动请求已提交”显示成最终成功，需模块 3 配套升级。
- 生成任务自身仍同步等待 ComfyUI 就绪，这是正确行为，不属于 UI 假死。
