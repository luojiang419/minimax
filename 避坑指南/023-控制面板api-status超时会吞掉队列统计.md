# 023-控制面板api-status超时会吞掉队列统计

## 问题
控制面板里 `H3 节点` 长期显示“检查中”，同时 `排队生成`、`已生成` 都显示 `-`。

## 原因
这三个字段共用同一个 Tauri 命令 `api_status()`，它请求后端 `/api/status`。

旧实现里 Tauri `get_json()` 的读取超时固定为 2 秒；但 `/api/status` 会执行 ComfyUI 状态探测，ComfyUI 忙、正在加载模型或响应变慢时，后端可能超过 2 秒才返回。此时后端日志仍可能记录 `GET /api/status 200 OK`，但控制面板侧已经超时并把结果吞成 `None`。

前端拿不到 `apiStatus` 后会显示默认值：
- `H3 节点`：检查中
- `排队生成`：-
- `已生成`：-

## 避免方式
- 控制面板请求 `/api/status` 要使用比后端探测更长的超时，本次改为 10 秒。
- `/api/resources` 仍保持短超时，避免资源刷新拖慢 UI。
- 前端不要只显示“检查中”，能拿到 `backend.message` 时直接显示 ComfyUI 忙/未连接等原因。

## 排查命令
```powershell
Invoke-RestMethod -Uri http://127.0.0.1:7860/api/status -TimeoutSec 12 | ConvertTo-Json -Depth 8
```

如果命令返回包含 `h3_nodes`、`queue`、`works_count`，但控制面板仍显示 `-`，优先怀疑控制面板 exe 不是最新版，或 Tauri 侧请求超时/解析失败。

## 相关文件
- `control-panel/src-tauri/src/main.rs`
- `control-panel/src/main.js`
- `app/jobs.py`
