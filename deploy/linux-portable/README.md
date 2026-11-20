# MiniMax H3 Linux 便携部署包

适用 Ubuntu 24.04 LTS x86_64，使用 systemd 和 Python 3.12。安装期间需要访问系统软件源、PyPI 和 PyTorch 官方 wheel 仓库。压缩包包含工作台应用、已校验的 ComfyUI 后端与节点快照和安装脚本。模型权重由本机模型目录提供。

## 四张 A100 一键安装

宿主机先安装能在 `nvidia-smi -L` 中识别四张完整 A100 的驱动。此包 GPU 模式使用与源部署匹配的 PyTorch CUDA 13.0 wheel，使用支持 CUDA 13.0 的 NVIDIA 驱动，版本至少 580.65.06。参考 [NVIDIA CUDA 兼容性](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html) 和 [PyTorch wheel 索引](https://download.pytorch.org/whl/cu130/torch/)。

将 Windows 的 ComfyUI `models` 文件夹复制到目标机一次，保留 `diffusion_models`、`text_encoders`、`vae`、`loras` 等类别目录与文件名。以下示例将该目录放在 `/srv/minimax-models`，目录和权重文件需要允许 `minimax` 服务账号读取。

```bash
tar -xzf MiniMax-H3-Linux-Portable-0.1.21.tar.gz
cd MiniMax-H3-Linux-Portable-0.1.21
sudo bash install.sh --model-dir /srv/minimax-models
```

默认安装到 `/opt/minimax-workbench`。安装程序为模型目录建立符号链接。省略 `--model-dir` 时，可把 `models` 或 `model` 文件夹放在解包后与 `install.sh` 同一目录，也可把权重复制进 `/opt/minimax-workbench/models`。应用配置和生成结果写到安装目录内。

工作台默认监听服务器回环地址 `127.0.0.1:7890`。从另一台电脑访问时，建立 SSH 转发并打开该地址。

```bash
ssh -N -L 7890:127.0.0.1:7890 用户名@服务器地址
```

如果服务器在可信局域网或已有 HTTPS 反向代理，可在首次安装时选用 `--listen` 和 `--public-url`，例如 `--listen 0.0.0.0 --public-url https://workbench.example.com`。ComfyUI worker 保持回环监听。

## 集群和开机启动

一台四卡机器作为一个集群节点，服务按 NVIDIA UUID 发现显卡并启动四个独立 worker。主卡使用 8188，额外三张卡使用 18200、18201、18202。常规 H3 视频、Qwen 2.1 普通图片和 Openjutsu 任务分配到空闲卡。每张卡同一时刻执行一个任务。VSA、透明背景、部分独立扩展工作流与辅助超分继续使用主卡。

如果部署多台机器，分别传入各自的可达 `--public-url`，使用 `--cluster-key-file` 指定同一份至少 32 字符的密钥，然后在工作台的「设置 → 集群服务器」加入对方地址。单机安装时会生成本机独立节点身份和随机密钥。

```bash
systemctl status minimax-workbench
sudo /opt/minimax-workbench/venv/bin/python /opt/minimax-workbench/deployment/check.py --expect-gpus 4
```

安装完成后服务随 systemd 开机启动。GPU 模式下无卡开机可先使用网页，租卡后按 GPU 模式开机由 Supervisor 启动可见显卡的 worker。实际 A100 上用五条标准 H3 任务验证四条同时执行、余下一条排队。

## 0.1.21 的全局顺序与镜像修复

图片和标准H3视频可跨机分配到空闲显卡；每卡一次执行一项。任务列表按生成中、排队、历史分组，活动任务优先按提交序号显示。

需要把多台机器的入口合并为全局FIFO时，先按上文配置相同密钥并在设置页互加服务器，再在各机的`config/cluster.json`中设置同一个`queue_node_id`。该值是选定排序节点的真实ID，可从该节点`/api/cluster/status`的`node_id`读取；所有机器空闲后重启服务。两个入口会共用排序节点的持久队列，依次取得显卡后继续派发，实际生成保持多卡并行。排序节点不可达时，新提交不会旁路创建另一份队列。单机安装及未配置此字段时使用本机队列。

本版本包含镜像克隆时的独立节点/队列身份迁移，以及清理缓存时保护无源码编译模块的修复。安装包不包含B/C私有配置、密钥、上传素材或任务库。实际显卡验证为B单卡与C双卡的三张RTX 4080 SUPER：六条0.6MP、10秒、20步视频全局顺序及三卡并行通过；四卡A100仍需在接收设备验收。

## CPU 最小验收

在独立无卡 VM 安装时使用 `--mode cpu`。它安装 CPU PyTorch 并运行 ComfyUI CPU 后端。工作台仍可访问，CPU 后端用于最小图验证。以下命令读取已接入的 `upscale_models/4x-UltraSharp.pth`，提交一张 16×16 图，验证 PNG 输出。使用其他超分模型可传入 `--upscale-model 文件名`。

```bash
sudo bash install.sh --mode cpu --model-dir /mnt/只读共享/models
sudo /opt/minimax-workbench/venv/bin/python /opt/minimax-workbench/deployment/check.py --cpu-smoke
```

H3 基础流程需要主模型、文本编码器和匹配的音视频 VAE。安装完成后，`check.py` 会列出缺失的 H3 权重。普通 Qwen 2.1 可复用目录中的原生权重或兼容 GGUF 组合。单独下载的 Openjutsu 或其他工作流也需要各自配套权重。Windows Python 环境、工作流运行库和二进制插件由各自平台管理。
