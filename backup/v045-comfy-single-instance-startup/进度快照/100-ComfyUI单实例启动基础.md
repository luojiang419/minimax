# 100 - ComfyUI 单实例启动基础

生成时间：2026-08-20

## 已完成内容

- 新增跨进程文件锁，覆盖 Web 重启和多进程交叠时的 ComfyUI 启动竞态。
- 将健康检查失败与端口实际占用分离；8188 已监听时只等待现有实例，不再重复启动。
- 已托管的 ComfyUI 子进程仍存活时复用原进程。
- 端口判断增加 TCP 连接、系统监听表和独占绑定三层确认。
- 新增 4 项单实例与并发测试。

## 当前模块与修改文件

- `app/process_lock.py`
- `app/config.py`
- `app/comfy_client.py`
- `tests/test_comfy_single_instance.py`
- `避坑指南/049-大段替换需检查旧分支残留.md`

## 代码前后对比

### 修改前

```python
if not self._is_ready() and not _is_tcp_port_open(COMFY_HOST, COMFY_PORT):
    self._process = subprocess.Popen(command, ...)
```

- 短 TCP 连接失败会直接进入启动分支。
- `threading.Lock` 只能约束当前 Python 进程。

### 修改后

```python
with InterProcessLock(RUNTIME_DIR / "comfy-start.lock", timeout_seconds=185):
    if self._process is not None and self._process.poll() is None:
        self._wait_until_ready(self._process)
    elif _is_tcp_port_in_use(COMFY_HOST, COMFY_PORT):
        self._wait_until_ready()
    else:
        self._process = subprocess.Popen(command, ...)
```

- 跨进程串行化启动决定。
- 端口占用但健康检查超时时明确拒绝创建第二实例。

## 验证结果

- `python -m unittest tests.test_comfy_single_instance -v`：4 项通过。
- `python -m unittest discover -s tests -v`：52 项通过，0 失败。
- `python -m py_compile ...`：通过。
- 当前本机 8188、7860 均为空闲，本轮未启动真实 ComfyUI。

## 待办清单

- [ ] 将同步 180 秒启动改为后台状态机。
- [ ] 控制面板改为异步提交和阶段反馈。
- [ ] 增加 API 幂等与 UI 回归测试。
- [ ] 递增版本、编译发布并创建大模块备份。

## 下一步

实现非阻塞、幂等的 ComfyUI 启动状态机，使 `POST /api/comfy/start` 快速返回，并由 `/api/status` 暴露启动阶段。

## 已知问题与恢复说明

- 当前同步 API 行为尚未改变，首次启动仍可能等待最多 180 秒。
- 单实例保护已生效，但需要模块 2 才能消除控制面板长时间等待。
