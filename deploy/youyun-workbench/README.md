# 优云工作台 Web 部署

部署基线为已公开的 0.4.199 累计源码 `b596dbe7bb62c4c96fb6f9fb94ae3c0c07a99bb4`，独立目录 `/root/minimax-workbench`。这是现有优云 ComfyUI 的 Web 客户端部署，不制作安装包。

源码载荷包含 `app`、`web`、`comfy_extensions`、`scripts`、`desktop-workbench/src-tauri/prompts`、`requirements.txt`、`THIRD_PARTY_NOTICES.md`。外部 ComfyUI 继续使用自己的运行时，因此不带旧的 `scripts/h3-linux-dependencies.json` 固定快照，也不运行旧后端安装流程。完整工作台主源码不作修改。

`configure.py` 在新部署目录初始化模型与工作流配置，引用 `/model` 权重，建立轻量软链接与外部模型登记，安装工作台调度器、路径桥和缓存诊断节点。首次修改原 ComfyUI 启动脚本前，备份至 `deployment/backups/start-comfyui.sh`；只增加 `MINIMAX_PROJECT_ROOT` 环境变量。已有部署修改过模型配置后，不应重新运行初始化脚本覆盖配置。

现有 py312 环境补装了 `python-multipart==0.0.20`。工作台使用 `start.sh`，由 `/etc/supervisor/conf.d/minimax-workbench.conf` 托管，监听 `0.0.0.0:6008`，复用用户已提供的优云 HTTP 映射。ComfyUI 保留原端口 6006 和原启动脚本；安装工作台节点后，确认队列为空再重启加载。

正式入口：[优云工作台 / 算力节点](https://6008-cpod-1yaagvihsos9.pod.compshare.cn/)。用户在 2026-11-29 提供此已开放的链接，并明确授权移除原控制面板；不需要新增端口或登录控制台。

`use-public-6008.py` 在确认图片、视频任务均结束后执行切换：将原 `/start.d/zealman-panel.sh` 移入 `deployment/backups/`，停止原 Node 控制面板，再重启工作台接管 6008。保留旧面板源码，因为其 ComfyUI 启动脚本仍在使用；`boot-comfy.sh` 单独负责开机启动 ComfyUI。切换不重启正在运行的 ComfyUI。

通过公网 `/api/node-info` 检查 `api=minimax-compute-node, version=1`，再将根地址加入桌面工作台的算力节点。部署阶段本机临时 SSH 转发不是正式入口，切换后停止，不保存 SSH 密码到项目。

检查命令：

```bash
supervisorctl status minimax-workbench
curl http://127.0.0.1:6008/api/status
curl http://127.0.0.1:6008/api/image-studio/status
tail -n 30 /root/minimax-workbench/logs/web-error.log
```
