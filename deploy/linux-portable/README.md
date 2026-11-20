# MiniMax H3 Linux 便携部署包

适用 Ubuntu 24.04 LTS x86_64，使用 systemd 和 Python 3.12。安装期间需要访问系统软件源、PyPI 和 PyTorch 官方 wheel 仓库。压缩包包含工作台应用、已校验的 ComfyUI 后端与节点快照和安装脚本。模型权重由本机模型目录提供。

## 四张 A100 一键安装

宿主机先安装能在 `nvidia-smi -L` 中识别四张完整 A100 的驱动。此包 GPU 模式使用与源部署匹配的 PyTorch CUDA 13.0 wheel，使用支持 CUDA 13.0 的 NVIDIA 驱动，版本至少 580.65.06。参考 [NVIDIA CUDA 兼容性](https://docs.nvidia.com/deploy/cuda-compatibility/minor-version-compatibility.html) 和 [PyTorch wheel 索引](https://download.pytorch.org/whl/cu130/torch/)。

将 Windows 的 ComfyUI `models` 文件夹复制到目标机一次，保留 `diffusion_models`、`text_encoders`、`vae`、`loras` 等类别目录与文件名。以下示例将该目录放在 `/srv/minimax-models`，目录和权重文件需要允许 `minimax` 服务账号读取。

```bash
tar -xzf MiniMax-H3-Linux-Portable-0.1.20.tar.gz
cd MiniMax-H3-Linux-Portable-0.1.20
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

## CPU 最小验收

在独立无卡 VM 安装时使用 `--mode cpu`。它安装 CPU PyTorch 并运行 ComfyUI CPU 后端。工作台仍可访问，CPU 后端用于最小图验证。以下命令读取已接入的 `upscale_models/4x-UltraSharp.pth`，提交一张 16×16 图，验证 PNG 输出。使用其他超分模型可传入 `--upscale-model 文件名`。

```bash
sudo bash install.sh --mode cpu --model-dir /mnt/只读共享/models
sudo /opt/minimax-workbench/venv/bin/python /opt/minimax-workbench/deployment/check.py --cpu-smoke
```

H3 基础流程需要主模型、文本编码器和匹配的音视频 VAE。安装完成后，`check.py` 会列出缺失的 H3 权重。普通 Qwen 2.1 可复用目录中的原生权重或兼容 GGUF 组合。单独下载的 Openjutsu 或其他工作流也需要各自配套权重。Windows Python 环境、工作流运行库和二进制插件由各自平台管理。

## 同进程多卡预览

同型号、同显存容量的 NVIDIA Ampere 或更新架构显卡，可在新机安装时显式启用同进程模式。

```bash
sudo bash install.sh --gpu-workers threads --model-dir /srv/minimax-models
```

工作台通过原有多个回环端口管理执行槽。端口共用一个 ComfyUI PID，每个执行线程绑定自己的 GPU，各自维护任务队列、历史、输出、进度和模型卸载状态。安装仍可选择 processes 模式。

预览模式适用 ComfyUI 0.43.0 的标准 H3 文本、首尾帧及图片参考流程。请使用工作台的标准生成方案、safetensors 权重和 Euler 或 RES Multistep 采样。初始节点清单覆盖这些流程和 CPU 超分验收。需要 GGUF、VSA、其他加速插件、视频或音频参考、独立工作流及自定义节点时，使用 processes 模式。线程模式按 SHA-256 校验目标 ComfyUI 模块和已开放的自定义节点。

safetensors CPU 权重按写时复制文件映射读取。原始权重页可共享，权重被改写时使用私有页。每个执行槽仍各自持有模型对象、显存权重以及推理缓存。旧版 PyTorch 权重沿用原有加载方式。显存管理采用普通估算加载，关闭动态显存、异步卸载和内存锁页。释放模型时限定当前执行槽，PyTorch 进程级空闲显存缓存由分配器管理。进程故障会影响整组槽位。

安装后核对四卡就绪、共用 PID 和 CUDA 设备绑定。

```bash
sudo /opt/minimax-workbench/venv/bin/python /opt/minimax-workbench/deployment/check.py --expect-gpus 4
```

在 GPU 主机用五条标准 H3 任务评估并发、排队、取消及主机内存峰值。WSL 的 CPU 验证可覆盖线程隔离与文件映射，不能代替四卡 CUDA 生成验收。
