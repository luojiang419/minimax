# WDDM 显存统计差异导致门禁误拦截

## 现象

ComfyUI `/system_stats` 报告约 4.1 GB 空闲，但 `nvidia-smi` 只有约 1.2 GB；控制面板门禁因此提示低于 2 GB，即使任务队列已经空闲也无法再次生成。

## 原因

Windows WDDM 下，ComfyUI 的 CUDA/DynamicVRAM 可用量与 `nvidia-smi` 的全局显存统计口径不同，桌面合成和其他 GPU 程序的占用也会被计入后者。旧逻辑直接把全局空闲值与预留值比较，且未先释放 ComfyUI 自身缓存。

## 修复

生成前先请求 ComfyUI `/free` 释放自身 GPU 缓存，再轮询显存；只有释放后仍低于预留值才阻止新任务。启动时同时使用 `--reserve-vram` 和 `--vram-headroom`，分别覆盖模型预算和外部压力余量。

