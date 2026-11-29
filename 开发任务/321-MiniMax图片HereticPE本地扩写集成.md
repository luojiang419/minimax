# MiniMax 图片 Heretic PE 本地扩写集成

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：已核对第三方仓库；正在接入可选本地扩写生图流程。
- 下一步：下载校验 PE 权重，适配 ComfyUI 文本生成，完成真实扩写及 2K 出图。
- TODO：资源与工作流登记；串行扩写和显存释放；参数与取消回归；实际生成及视觉核验；本地提交。
- 最近验证：现有图片主模型/INT8 编码器/VAE 可复用；GPU RTX 4070 Ti SUPER 16GB；运行时 PyTorch 2.11.0+cu128。
- Git：`feat/minimax-image-heretic-pe`，基线 `40d1cdab`；已有 ARM 等大量未提交修改须保留；今日 GitHub 检查标记已存在，不重复联网同步。

## 接入约定

仓库 https://huggingface.co/tuanlai001/H3-IMAGE-PE-HERETIC-NVFP4-COMFYUI 提供提示词扩写模型，不能替代 MiniMax 生图主模型或 H3 条件编码器。固定来源提交 `5d575fc74108abb24598f5fd359cc051a57f9a72`，权重 `minimax-h3-image-pe-t2i-abliterated-nvfp4.safetensors`，17,916,218,947 字节，SHA256 `6681cfa840a23c2371a2ef3e3cc81d77e2f285444e9a7d572451da798f48e57a`。

新增同一家族可选文生图工作流，原生工作流和默认设置保持用户选择。PE 使用 CLIPLoader + TextGenerate，扩写结果保留在任务记录，卸载 PE 后再运行现有 W4A8 六步 CFG1 生图。新流程不调用云端助手，不对参考图编辑使用 T2I PE。模型独立按需下载，禁止夹带升级包；不发布或修改现有完整依赖清单。

验收须覆盖：资源固定哈希、缺件下载、精确工作流路由、参考图拦截、扩写输出检查、取消与失败传播、原工作流回归；在本机真实执行本仓库 PE 扩写和图片生成并查看输出。不能将其他模型扩写或原始提示词直接出图冒充 PE 验收。
