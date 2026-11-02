# ComfyUI 0.43升级后的VSA与Sage兼容

表现：标准H3及新换人能运行，严格VSA在首次采样发生`Fatal Python error: Aborted`；Sage提示导入`_fused`时DLL缺失。

根因与证据：0.43新增分配编译器会捕获VSA的流式QKV生产器，崩溃栈停在H3分配图输出复制。关闭该编译器后，同一VSA图完成200次内核调用，无dense回退和错误。现有Sage扩展版本`2.2.0+cu128torch2.10.0andhigher.post6`仍依赖CUDA12 runtime；新版Torch使用CUDA13，只有其DLL时无法导入Sage。

解决：完整依赖清单携带`launch_args: ["--disable-comfy-compiler"]`，由`ComfyClient`启动时应用；保留即时执行及动态显存管理。Sage完整包和经SHA验证的`torch/lib/cudart64_12.dll`一起加入新Python覆盖层，与Torch2.11+cu130并存。不要把旧Torch的整套DLL加入系统PATH，也不要把整个基础Python降级。`scripts/build_h3_dependencies.py --profile scripts/openjutsu-runtime.json`可重建这些固定依赖。

验证：RTX4070TiSUPER上Sage CUDA张量输出有限，完整H3 Sage采样通过；严格VSA、低显存H3、标准H3、Qwen2.1和新换人均有实际输出。证据见`outputs/openjutsu-validation`及任务273。未来升级核心或这些二进制版本必须重跑实际采样，节点注册成功不足以证明内核兼容。

此外：无音轨视频必须同时保留VHS兼容补丁与`H3SoundtrackOrSilence`接管，单独修VHS仍会让H3时间线收到空音频。
