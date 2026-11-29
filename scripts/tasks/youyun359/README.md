# 优云 GPU 复用与最小验收

本任务使用服务器现有 `/root/ComfyUI`（6006）和 Python 3.12 环境，模型直接引用优云 `/model` 共享库。没有下载大型权重、安装 Python 包、替换 ComfyUI、修改原面板或启动脚本。远端工具目录为 `/root/minimax-youyun359`。

## Qwen Image 2.1

复用原生 INT8 主模型、Qwen3VL 8B INT8 编码器、BF16 VAE 和原生 Qwen 2.1 节点；512×512、4 步出图约 33.11 秒。PNG 已完整解码并查看。

## H3 标准

复用 FL2VA pruned INT8、Qwen3VL 32B INT8 编码器和音视频 VAE；608×352、4 步首跑约 66.72 秒。请求 1 秒按合法帧网格得到 39 帧、24fps、1.625 秒的 H.264/AAC 双声道视频；FFmpeg 全片解码通过。

## SageAttention

复用 `PathchSageAttentionKJ`、SageAttention 2.2.0（包含 sm89）。`BasicGuider` 使用 Sage 节点输出，日志确认 `Using sage attention mode: auto`，实际执行了 4 步采样并输出视频。热运行约 6.29 秒，不能与标准首跑直接计算加速倍数。

## 本地 AI 助手

复用共享库的 `Qwen3-VL-8B-Instruct-abliterated-v2.0.Q4_K_M.gguf` 和镜像已有 `llama_cpp`。日志确认 `offloaded 37/37 layers to GPU`，实际返回图片、视频两类英文提示词。完成后关闭模型，再交给 Qwen/H3 生成，避免助手与生成模型同时占用显存。

## 使用方法

在服务器执行，ComfyUI 需已启动且队列空闲：

```bash
cd /root/minimax-youyun359
bash scripts/tasks/youyun359/run.sh qwen
bash scripts/tasks/youyun359/run.sh standard
bash scripts/tasks/youyun359/run.sh sage_attention
bash scripts/tasks/youyun359/run.sh assistant
# 优化自定义创意并执行最小生成；省略 --family 会验收图片和视频两条链路
bash scripts/tasks/youyun359/run.sh assistant --family qwen21 --prompt '木桌上的红苹果，柔和日光' --generate
bash scripts/tasks/youyun359/run.sh assistant --family h3 --prompt '木桌上的红苹果，固定镜头，安静环境' --generate
```

`run.sh` 复用镜像的 Python 和 CUDA 库顺序，预加载系统 `libstdc++`；不修改系统环境文件。每次命令运行结束即退出，没有新增常驻服务。上述命令会重新生成测试作品并更新同名验收记录；首次验收的归档保存在 `outputs/youyun359/evidence.tar.gz`。

结果位于 `/root/minimax-youyun359/outputs/youyun359/`，生成文件位于 `/root/ComfyUI/output/`。`*-prompt.json` 为 ComfyUI API 格式，可用 `POST http://127.0.0.1:6006/prompt` 提交 `{"prompt": <文件内容>}`。这是 API 图，不是画布格式。

## 验证范围

本次按最小生成验收链路。H3 仅 4 步，可见欠采样纹理，未验收正式画质、长视频、高分辨率或多参考生成；Ref2VA 只核对权重存在。此次没有部署完整工作台 Web，也没有验证公网端口映射。完整 history、输出 SHA256、共享库解析路径和 GPU 证明见同目录 `report.json`；本地完整归档见项目 `outputs/youyun359/`。
