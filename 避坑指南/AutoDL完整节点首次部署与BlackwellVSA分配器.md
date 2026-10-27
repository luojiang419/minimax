# AutoDL 完整节点首次部署与 Blackwell VSA 分配器

表现：旧 Linux 节点快照缺少 `FastH3VSAPatch`，页面虽有四步模式但不能执行；新 96GB RTX PRO 6000 Blackwell 在 CUDA 13 默认 `cudaMallocAsync` 下，VSA 内核启动后出现 `CUDA error: invalid argument`，并在 `CUDAMallocAsyncAllocator::free_impl` 触发进程退出。图片、标准 H3 和 Ref2VA 克隆正常。

处理：完整自用 Linux 清单包含 `portable_nodes`，只从已有 SHA-256 校验包提取平台无关的 VSA 源码和许可，保留原 Linux 后端/二进制。节点 `deployment/node-env.json` 设置 `MINIMAX_CUDA_ALLOCATOR=native`，`run_service.py` 启动 ComfyUI 时显式加入 `--disable-cuda-malloc`。不保留 `CUDA_LAUNCH_BLOCKING=1` 诊断选项，不静默回退稠密注意力。

验证：2026-10-27 新实例 `pro-79311431a50d` 上，关闭同步诊断后 `f02b1b76-8485-4f25-892f-2480b5466a02` 四步生成成功且全片解码通过。同步诊断复验记录 200 次 VSA 内核、`dense_fallbacks=0`、`errors=0`。该结论针对本次已验证的驱动/PyTorch/Comfy Kitchen 组合，不外推全部 Blackwell 环境。证据在 `outputs/node224/`。

首次部署还须补齐 Supervisor 配置、`repair-node.py`、动态地址读取模块与网关依赖；它们属于初始主机配置，不由轻量应用升级包覆盖。完整自用包必须采用 `full-models.json`，不可复用视频公开版的精简模型清单。最新 KJNodes 使用 `_safe_load_cuda_snapshot`，输入限制安装器应识别此入口后继续替换为项目受限加载器，未知实现仍中止。

辅助 llama 构建需要固定 `b11100` 源码归档，新机器不能假设部署目录已有归档或 `vendor/`。从官方源获取后先验证固定 SHA-256，创建父目录再编译；若服务器无法访问源码站，可在本机校验同一归档后传输，不能跳过校验。只构建所需 API 服务，关闭额外 Web UI 下载，避免无关网络请求拖住自检。
