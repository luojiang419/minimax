# 优云工作台复用预装 ComfyUI

2026-11-29，节点 cpod-1yaagvihsos9，ComfyUI 0.46.3。

## 外部权重已登记但图片状态仍报缺失

表现：单节点 `/object_info/UNETLoader` 已出现 `external/...` 权重，但完整 `/object_info` 仍返回旧列表，工作台图片状态误报缺失。

根因：预装的 `zealman-web-speed` 优化按模型目录 mtime 缓存完整节点信息；工作台只更新外部模型 JSON，没有改变目录 mtime。

处理：初始化时提前登记全部已绑定的权重并建立对应软链接，随后更新实际模型目录 mtime，触发原有缓存失效。参见 `deploy/youyun-workbench/configure.py`。权重继续读取公共盘，不复制。验证：图片状态 `ready=true`，实际生成 1024×1024、20 步 Qwen2.1 成功。

## 视频请求提示 H3ReleaseBackendCache 不存在

根因：独立 Web 客户端连接的是已启动的外部 ComfyUI，未经过工作台管理后端的启动安装流程。

处理：将工作台自带 `h3_generation_diagnostics`、`minimax_unbounded_scheduler` 和 `minimax_external_models` 安装到原 ComfyUI custom_nodes；在原启动脚本设置 `MINIMAX_PROJECT_ROOT=/root/minimax-workbench`。确认后端队列为空，再通过原启动脚本重启。`/object_info/H3ReleaseBackendCache` 已返回节点，后续 H3 请求进入编码阶段。

外部预装后端保留其 Python、Torch、CUDA 库和原启动脚本；不用旧 Linux 固定快照覆盖。工作台由 Supervisor 托管。最终入口复用用户提供的 6008 公网映射；用户授权停用原控制面板后，工作台直接监听 6008，不依赖本机 SSH 转发。原 `/start.d/zealman-panel.sh` 需一并停用，防止重启后原面板抢端口；ComfyUI 改为单独开机启动。
