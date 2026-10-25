# RTX 20 系 H3 的 ConvRot 精度绑定错误

表现：RTX 2070 在 SamplerCustomAdvanced 阶段报 `ConvRot INT8 execution requires BF16/FP16 activations`，调用链进入 `ChunkedKitchenQKVProjector` / `HeldConvRotINT8QKV`。

根因：H3 核心声明 BF16/FP32；SM75 无原生 BF16，默认 FP32。优化策略根据 INT8 权重选择了只接受 BF16/FP16 激活的快速投影路径，缺少实际计算精度检查。

不能简单向 H3 加入 FP16 并强制半精度。真实 FL2VA/REF2VA 权重的连续块检查发现后段数值超出 FP16 的 65504 上限；稳定 FP32 验证中实际残差可达约 48 万。只检查第一块会漏掉这个问题。

解决：保留模型核心与精度选择。在优化计划中根据 `manual_cast_dtype` 或模型实际推理精度选 standard QKV；运行时投影器对不支持的精度提前返回未选中，使用已有兼容路径。继续保留 INT8 模型权重、CPU 卸载和分块计算。

验证：`scripts/validate_h3_turing.py` 从公开完整快照恢复后的源码执行，模拟 SM75/SM86/SM89/SM120 精度选择；4070 Ti SUPER 使用两个真实模型的各 50 个块连续传递输出，共 100 块 FP32 结果有限。它不等于 RTX 20 系真机完整视频生成验收。

发布：通过 `scripts/apply_h3_turing_compat.py` 固定 SHA-256 补丁及标准完整依赖构建器生成新版本；H3/Qwen 双清单同时更新，旧版本目录不可覆盖。任务记录见 `开发任务/221-RTX20系H3精度兼容与魔塔自动补齐.md`。
