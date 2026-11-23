# 018-ComfyUI节点耗时补丁要重启后端

生成时间：2026-08-06

## 问题
修改 `vendor/ComfyUI/execution.py` 后，如果不重启 ComfyUI 后端，`logs/comfyui.log` 不会出现新的节点级耗时日志。

## 正确做法
- 停止当前占用 8188 端口的 `vendor/ComfyUI/main.py` 进程。
- 使用项目虚拟环境启动：

```powershell
.\.venv\Scripts\python.exe -c "from app.comfy_client import ComfyClient; ComfyClient().ensure_running(); print('ComfyUI ready')"
```

## 踩坑点
- 直接用系统 `python` 调用 `ComfyClient.ensure_running()` 可能缺少 ComfyUI 依赖，例如 `sqlalchemy`。
- 端口 8188 的实际监听进程才是真后端；有时会看到同启动链上的空工作集 Python 进程，不代表两个后端都在监听。

## 后续规避
涉及 ComfyUI 源码诊断补丁时，统一先确认 8188 监听 PID，再重启后端并跑一轮短验证。
