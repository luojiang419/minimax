# Windows ARM64 的 CUDA 环境必须隔离 x64 覆盖层

表现：华硕创14 N1X 可运行 x64 工作台界面，但原生 ARM64 GPU 推理不能使用随旧包分发的 x64 Python 扩展；直接套用现有修复机制会触发架构检查或 DLL 加载失败。

根因：界面/API 的 Windows x64 兼容能力不意味着原生 ARM64 Python 能导入 x64 `.pyd` 和 CUDA DLL。旧工作台 `h3-python` 覆盖层、`PYTHONPATH` 和默认 SageAttention 也可能把错误架构带入子进程。

处理：保留 x64 API，使用固定官方 ARM64 完整环境及对应 ARM64 comfy-kitchen/aimdo，只给推理子进程选择原生解释器并清除 Python 路径污染。使用原生 SDPA 和明确的基础自定义节点列表；CUDA 运算、节点注册、实际视频生成和解码全部通过后再激活。

验证边界：本次官方分卷下载、SHA256、原生库 PE 类型、安装事务/失败恢复测试已在开发机验证；开发机是 x64，N1X 实际推理仍需通过安装器在目标机验证。

另外，不能仅凭 PE `Machine=0x8664` 判断 Microsoft CRT 一定不可用于 ARM64。官方环境中的 `vcruntime140_1.dll` 实际为 Microsoft 有效签名、含非零 `CHPEMetadataPointer` 的 ARM64X 混合库。其他附带的旧 PyOpenGL x86/x64 GLUT 库与 H3 无关，修复器只从本次新解包的原生环境中移除，不清理用户目录。
