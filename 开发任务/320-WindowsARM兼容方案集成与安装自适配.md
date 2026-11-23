# [CODEX_LONG_TASK_CONTINUE_V3] Windows ARM 兼容方案集成与安装自适配

- 当前状态：Windows 工作台 0.4.186 已发布到魔塔，自动更新入口已生效。
- 目标机验收：在已用原修复包跑通的 ARM 机器上覆盖安装后，复测一次 H3 生成。
- 最近验证：138 项定向用例通过。安装器实际解包 586 项载荷、230 项网页资源的 SHA-256 一致，35 组累计能力检查通过。包内模拟 sm_121 的 ARM 设置页和 `/api/generate` 提交及归档通过。x64 RTX 4070 Ti SUPER 实际出片并完整解码。
- Git：发布分支 `release/workbench-0.4.186-arm-compat`，基线 `0455837e`，构建源码 `bf805f35`。
- 目标机复验：原 ARM Compat 1.0.0 已由用户在实际 ARM 机器上验证。当前开发机为 x64，0.4.186 包内的 ARM 调用使用了模拟主机信息和 GPU 执行替身。

## 适用安装与调用

在已经通过原修复包生成 H3 视频的安装目录上运行 0.4.186 安装器。兼容方案以 Windows ARM64、x64 Python 3.12、PyTorch 2.11 cu128、ComfyUI 0.33.4 为基线。升级包携带工作台代码与兼容节点，沿用该目录的运行时与模型。安装及启动阶段自动识别主机和解释器架构，检测结果写入 `config/hardware-profile.json`，工作台启动后 `/api/config` 返回 `runtime_architecture`。

在 ARM 兼容模式下关闭 DynamicVRAM，移除 cuDNN SDPA 优先项，跳过依赖新后端的显存节点。sm_121 的 SageAttention 降级为标准注意力，Turbo + SageAttention 降级为 Turbo。VSA 预览在这套运行时降级为标准方案。已识别的兼容快照会继续保留，工作流若明确要求更新的图片后端，将报告所需版本。现有的兼容节点提供后端身份，用于核对启动时已存在的监听进程。

原修复包的源码 ZIP SHA-256 为 `4b88e09a924ffcdb9df85cde0db8cb1e515b26d7839e9c130aa03669e5ba279d`，12 项文件哈希与原清单一致。正式安装器为 56,906,890 字节，SHA-256 `5e41053524a9c3bfdb3c13b160debae40ddf8e085d54c0173195988a519605c1`。

## 验证记录

- Inno Setup 的升级和完整安装后置钩子均通过独立安装试验，已比对原有设置、输入、输出和模型文件的哈希。
- 解包版对 ARM64、x64 Python 和 sm_121 进行模拟，显示标准注意力，`/api/generate` 完成任务调度与成片归档。GPU 推理由测试替身提供。包内 Edge 页面错误为 0。
- x64 实测经正常工作台 API，ComfyUI 0.43.0 与 RTX 4070 Ti SUPER 以标准模式生成 H.264/AAC，608×352、39 帧，完整解码成功。首轮隔离试验的运行时目录连接导致依赖写入失败，切换为独立目录后复测通过。
- 克隆旧设置迁移测试有一项期望 20 步而实际 8 步，0.4.185 基线已复现。

证据位于 `outputs/arm-integration320/`，安装器与包内载荷凭据位于 `release/workbench-arm-compat-0.4.186-candidate/`。

## 魔塔发布

2026-11-24 00:03:27（北京时间）完成公开验收。以正式版 0.4.185 为累计基线，七份依赖清单逐字节一致，416 个公开资源条目检查通过。安装器匿名完整回下载的大小和 SHA-256 一致，偏移 0 和 1024 的分段读取均返回 206 且内容一致。普通和去缓存的更新索引均指向 0.4.186。

[魔塔 Windows 安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.186/MiniMax-H3-Workbench-Setup-0.4.186.exe)
