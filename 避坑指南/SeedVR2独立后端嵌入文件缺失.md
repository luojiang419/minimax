# SeedVR2 独立后端嵌入文件缺失

工作流中心显示 SeedVR2 模型就绪，ComfyUI 接受任务后在超分节点报 `FileNotFoundError: pos_emb.pt`。节点还需要同目录的 `neg_emb.pt`。

MOSS 独立兼容快照缺这两个节点自带文件，`app/moss_runtime.py` 的节点复制也会跳过 `*.pt`。应用实际从 `outputs/runtime/moss-backend/custom_nodes/ComfyUI-SeedVR2_VideoUpscaler/` 加载节点。

从已安装的工作流扩展环境中查找同一 SeedVR2 节点的两个嵌入文件，用 `scripts/workflow-dependencies.json` 的对应条目核对 SHA-256。将两文件链接到实际加载的节点目录。本机 8 帧、128×128 的测试片段已通过运行，并输出 8 帧、256×256 视频。测试日志还确认了 3B 和 VAE 从 G 盘共享路径加载。
