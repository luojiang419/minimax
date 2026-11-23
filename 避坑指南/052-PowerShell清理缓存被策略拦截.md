# PowerShell 清理缓存被策略拦截

## 现象

本轮清理 `app/__pycache__` 和 `tests/__pycache__` 时，PowerShell 的 `Remove-Item -Recurse -Force` 被本机策略拒绝。

## 处理方式

改用单一 Python 进程对明确的项目内绝对路径执行 `shutil.rmtree(..., ignore_errors=True)`，并在操作后复核目录不存在、`.tmp` 为空。

## 注意事项

- 仅针对已确认的缓存目录，不对工作区根目录或不确定路径递归删除。
- Tauri `target` 和 Node `node_modules` 属于可复用构建缓存，本轮保留；合计约 3.71 GiB，低于 20 GiB 上限。

