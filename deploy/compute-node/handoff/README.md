# MiniMax Studio 云服务器部署交付包 · Linux 0.1.34

适用 **AutoDL/同布局的 Linux x86_64 完整算力节点**。不是 Windows 安装器、优云现有 ComfyUI 薄客户端、云平台账号/计费服务、视频/克隆公开精简镜像，也不是无网络离线包。安装和执行命令时以**目标服务器**为准，不要使用原实例域名或从旧实例复制密钥。

| 项目 | 版本或状态 |
|---|---|
| Linux 应用 | **0.1.34**，Web 页面版本 **0.4.203** |
| 安装记录 | 2026-12-02，AutoDL 十七号；源码 `25475e08761a124d895da9c6a045735527cc4ad4` |
| Linux 依赖 | `20261103-openjutsu-linux-1`；Python 3.12、ComfyUI 0.43.0 |
| 公开更新 | 2026-12-03 查询时魔塔 Linux 索引指向 0.1.3；0.1.34 使用本地交付 ZIP，不从公开更新菜单获取 |

### 此版本包括什么

- 同一工作台提供 H3 音视频、Qwen 图片、克隆/深度视频、作品播放下载和 AI 片场入口；原部署曾实测 Qwen 图片、H3 视频带音轨及网页深度提取。
- 超分进度和成片在原视频卡片内显示；已有超分结果在重启后可重新显示。
- 「设置 → 文件与缓存 → 云端视频自动清理」支持不清理或 2 / 4 / 6 / 12 小时。只处理客户端确认已取回且回执匹配的云端视频；如需保留云端副本，新用户部署后选择「不清理」并刷新核对。
- 原始应用 ZIP 未改动；本交付包另外提供首次部署模板和已有节点本地升级入口。不包含模型权重、Python/ComfyUI 运行时、依赖 ZIP、账号密钥、旧任务或作品。依赖在目标机从魔塔按完整清单下载和校验。

## 第一步：校验包

```bash
sha256sum -c MiniMax-Cloud-Server-Linux-0.1.34-Deployment.sha256
unzip MiniMax-Cloud-Server-Linux-0.1.34-Deployment.zip
cd MiniMax-Cloud-Server-Linux-0.1.34
python3.12 deploy_node.py verify
```

如收到的只有本交付 ZIP，可将 `sha256sum` 输出与交付消息所列 SHA-256 比对。`build-manifest.json` 保留原构建格式；其中 URL 并不是 0.1.34 的公开下载入口，部署使用交付目录内的原始 ZIP。

## 路线 A：升级已有完整算力节点

适用于已有 `/root/minimax-node`、本机 Python 3.12 venv、主 Supervisor 和已配置的 `linux-updater`，且端口沿用 API `7890`、ComfyUI `8188` 的完整节点。不支持直接将公开精简版或其他部署形态转换为完整节点。如更新器尚未安装，但已有匹配的 `deployment/install_linux_updater.py`，先按原节点手册安装该服务。升级前备份节点配置和作品，暂停提交新任务，待生成和上传空闲。若现场已有更新等待或进行中，先完成当前更新，不覆盖其状态。已是 0.1.34 或更高版本无需执行升级。

```bash
CTL=/root/miniconda3/bin/supervisorctl
CONF=/root/minimax-node/deployment/supervisord.ini
"$CTL" -c "$CONF" status
"$CTL" -c "$CONF" stop linux-updater
/root/minimax-node/venv/bin/python deploy_node.py upgrade
"$CTL" -c "$CONF" start linux-updater
```

上述只先暂停更新器；最后一行在前一步报错时也要执行，以恢复更新器。真正安装交给现有更新器：等待空闲、校验本地 ZIP、备份托管文件并重启所需服务；不会覆盖私人 `config/`、作品、权重目录。等待验收通过后再提交任务。可查看 `/root/minimax-node/logs/linux-updater.log` 和 `outputs/runtime/server-updates/state.json`，失败先看回退结果，不手工覆盖应用目录。

## 路线 B：在新 AutoDL 实例部署

这条路线使用与已有节点相同的应用和依赖，**不是已预装 CUDA 的系统镜像**。需要 root、平台提供的 Python 3.12（以下按 `/root/miniconda3/bin/python`）、匹配的 NVIDIA 驱动/CUDA PyTorch、`/usr/local/bin/node` 与 `npm`、`ffmpeg/ffprobe`、`curl`、`flock`、`unzip`，及可用数据盘。建议基于平台已有的 ComfyUI/CUDA 镜像；要求 `nvidia-smi` 能识别显卡。CUDA 运行时自动补齐需预留至少 12 GiB，模型空间另计。完整模型优先挂载 AutoDL 公共库 `/.autodl-model/data`，也会查找 `/root/ComfyUI/models`、`/root/autodl-tmp/models`；部分 `public_only` 项未匹配时需挂载或放置清单指定的同一权重，不会从项目服务器无条件下载整套大模型。

1. 确认 `/root/minimax-node`、`/root/minimax-comfy` 都尚不存在，且 6008、7890、8188 没有其他服务占用。若 6008 已有平台控制面板，先由管理员安排切换；本包不关闭其他业务。
2. 初始化应用，把现有工作台底座保留在原处；不要把 `MINIMAX_COMFY_DIR` 改为其他业务的 ComfyUI。

```bash
BASE=/root/miniconda3/bin/python
"$BASE" deploy_node.py prepare
cd /root/minimax-node
"$BASE" -m pip --version
"$BASE" -m pip install supervisor==4.3.0
"$BASE" -m venv --system-site-packages venv
venv/bin/python -m pip install -r deployment/native-repair.txt
npm --prefix gateway-runtime ci --omit=dev
```

3. 核对 `deployment/node-env.json` 中的路径。如需把 GPU 运行时放到数据盘，配置 `MINIMAX_RUNTIME_ROOT` 为独立目录。接入当前实例的模型；此步骤会校验权重，部分资源可能下载，所用流程缺资源请先补齐：

```bash
MINIMAX_COMFY_DIR=/root/minimax-comfy venv/bin/python -u deployment/prepare_models.py
```

4. 根据目标环境配置 `config/gateway.json`。下例**仅用于平台入口受独立访问控制或隔离网络**的实例（它不提供登录认证，不应直接用于任意人可访问的公网）。如已有合适的网关策略，使用自己的配置；凭据和助手 API Key 由接收方自行配置。

```bash
printf '%s\n' '{"restrictNetwork":false}' > config/gateway.json
bash deployment/start-node.sh
```

启动自动校验/补齐 Linux 节点及后端，首次耗时取决于下载和 GPU 环境。6008 网关可先上线，实际就绪应以 `api/status` 的 `ready` 为准。需要开机自启时，在首次启动验收后把 `deployment/autodl.sh` 集成到目标实例的 `/etc/autodl.sh`；如已有脚本，保留其原业务入口。

## 验收

```bash
/root/miniconda3/bin/supervisorctl -c /root/minimax-node/deployment/supervisord.ini status
/root/miniconda3/bin/supervisorctl -c /root/minimax-node/deployment/gateway-supervisord.ini status
curl -fsS http://127.0.0.1:7890/api/server-updates/runtime  # version = 0.1.34
curl -fsS http://127.0.0.1:6008/api/node-info              # api = minimax-compute-node
curl -fsS http://127.0.0.1:6008/api/status                 # ready = true
curl -fsS http://127.0.0.1:6008/api/image-studio/status    # 所选图片工作流资源可用
```

打开目标机自己的 6008 平台映射地址，分别用一张小图和一段短 H3 视频验证提交、保存和播放。目标实例生成实测由部署者完成；此前 AutoDL 十七号的实测不能代替新实例验收。
