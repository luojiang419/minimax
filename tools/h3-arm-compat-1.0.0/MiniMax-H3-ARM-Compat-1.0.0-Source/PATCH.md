# PATCH：Windows on ARM 上的 H3 生成链修复

目标环境：Windows 11 ARM64（10.0.28000）+ NVIDIA RTX Spark N1X（sm_121）+ 工作台 0.4.182，随包运行时为 win_amd64，由系统 x64 模拟执行。

## 故障与修复

| # | 故障现象 | 根因 | 修复文件 / 行为 |
|---|---|---|---|
| 1 | 工作台启动后端即退出：`main.py: error: unrecognized arguments: --disable-comfy-compiler` | 依赖清单是 0.43 的，已装后端是 0.33.4，旧后端不认识新参数 | `app/comfy_client.py`：仅当已装 ComfyUI ≥ 0.43 才传该参数 |
| 2 | `Windows fatal exception: 0xC000001D`，模块 `nvcuda64.dll` 偏移 `0x3929F0`，进程被杀 | x64 模拟的 CUDA 驱动在 DynamicVRAM 虚拟显存路径（`model_use_more_vram → partially_load`）执行非法指令 | `app/comfy_client.py`：ARM 改用 `--disable-dynamic-vram`，不再传 `--lowvram` |
| 3 | 采样报 `cuDNN Frontend error: No valid execution plans built` | H3 注意力形状 (1,24,8360,128) bf16 下 Flash 不可用，cuDNN 建不了执行计划，而 ComfyUI 把 `CUDNN_ATTENTION` 放在优先级里 | 新增 `comfy_extensions/minimax_arm_compat`：启动时从 SDPA 优先级移除 cuDNN；`app/comfy_client.py` 负责安装该节点并设置 `MINIMAX_ARM_COMPAT=1` |
| 4 | `CUDA error: no kernel image is available`（SageAttention） | 随包 SageAttention 只带 ≤sm90 cubin，没有 sm_121 代码 | `app/h3_memory.py` 检测算力；`app/config.py` 自动降级：`sage_attention→standard`、`turbo_8step_sage→turbo_8step` |
| 5 | 服务另起一个后端到随机端口并崩溃（access violation） | 模拟环境下 psutil 把监听 socket 的 PID 报成 0，端口归属校验失败 | `app/service_endpoints.py`：端口占用时用 ComfyUI 的 `/prompt` 响应确认后端并复用 |
| 6 | 每次启动都尝试下载 4 GB 后端快照，卡在 `.part` | 应用已升到 0.4.182（清单要求 0.43），离线包仍是 0.4.155 / 0.33.4 | `app/h3_dependencies.py`：Windows ARM 上保留本机已验证快照，跳过自动替换 |
| 7 | `ModuleNotFoundError: No module named 'gguf'`，ComfyUI-GGUF 节点加载失败 | 缺包 | `repair.ps1`：检测到节点目录时补装 `gguf==0.19.0`；离线失败只告警 |

另：`app/python_runtime.py` 提供解释器是否为 win_amd64 的判断，供只带 win_amd64 轮子的可选依赖包（深度、透明背景、扩展工作流）提前给出明确错误。

## 文件清单

补丁文件（带 SHA-256 校验，见 `manifest.json`）：

```
app/arm_compat.py                              新增：ARM64 主机判定 + 兼容节点安装
app/python_runtime.py                          新增：解释器目标架构判定
app/comfy_client.py                            启动参数、兼容节点、环境变量
app/config.py                                  SageAttention 不可用时降级
app/h3_dependencies.py                         ARM 上跳过后端快照替换
app/h3_memory.py                               算力检测与 SageAttention 支持判断
app/service_endpoints.py                       复用已在运行的生成后端
app/clone_depth_runtime.py                     可选依赖的 x64 解释器守卫
app/image_background_runtime.py                同上
app/workflow_dependencies.py                   同上
comfy_extensions/minimax_arm_compat/__init__.py  新增：移除 cuDNN SDPA 后端
scripts/validate_h3_minimal_generation.py      新增：最小生成验证
```

## 修复后的启动参数

```
python main.py --listen 127.0.0.1 --port 8188 --disable-auto-launch
  --output-directory <安装目录>\outputs\comfy
  --disable-dynamic-vram --reserve-vram 2 --vram-headroom 2
```

环境变量 `MINIMAX_ARM_COMPAT=1` 使兼容节点生效。

## 验证

```powershell
runtime\python\python.exe scripts\validate_h3_minimal_generation.py --seed 42
```

判据：

- 返回 JSON `status = ok`；
- `video` 指向的 MP4 能被 `runtime\ffmpeg\ffprobe.exe` 解码；
- 608×352、约 39 帧、1.6 秒，含 H.264 视频与 AAC 音频流。

实测：冷启动约 162 秒，热启动 51–66 秒；服务接口 `POST /api/generate` 与直接提交 ComfyUI 均验证通过。

## 重新构建

```powershell
python scripts\build_arm_package.py --root <工作台源码或安装目录> --out dist\h3-arm-compat-1.0.0
```

构建脚本会用本机 `csc.exe` 把载荷打包进 `Setup.exe`；没有编译器时降级为「载荷 zip + 安装 cmd」。
