# HeartMuLa 在 16GB 显卡上首帧停滞

## 表现

2026-10-18，RTX 4070 Ti SUPER 16GB、Windows、PyTorch 2.11.0+cu128 环境运行 HeartMuLa-oss-3B-happy-new-year。模型权重装载成功，首个音频帧数分钟仍未返回，GPU 占用接近满载，显存约15.4GiB。

## 根因与边界

模型实际使用 BF16，参数存储约7.34GiB，并非误用FP32。官方代码的 `setup_caches` 默认按 backbone.max_seq_len=8192 为两路CFG预分配KV缓存，同时首帧注意力使用完整缓存长度；当前歌曲只需要2688个位置。机器还有桌面与其他应用占用显存，过大的缓存和首帧临时张量造成显存压力。Windows GPU计数器中该推理进程有约0.5GiB共享内存占用。

本次验证支持缩小缓存解决该场景；没有把所有首帧慢或所有Windows显存问题归为同一原因。

## 解决方法

本任务不修改上游库。在 `LocalPipeline._forward` 中，装载模型后、`setup_caches` 前，根据本轮输入计算缓存容量：

```python
needed = model_inputs["tokens"].shape[1] + max_audio_length_ms // 80 + 4
capacity = ((needed + 127) // 128) * 128
model.backbone.max_seq_len = min(model.backbone.max_seq_len, capacity)
```

容量覆盖全部提示词位置、本轮可能生成的音频帧及安全余量，不改变模型权重、BF16精度或CFG。单卡使用 `lazy_load=True`，生成模型完成后卸载，再装载FP32 HeartCodec。Windows首轮试听使用eager，避免额外Triton编译链。

实现位置：`tools/music_benchmark/standalone.py`。依赖覆盖层位于 `runtime/music-python`，不降级运行中的共享ComfyUI环境。

## 验证

- 缓存从8192降至2688后，显存约12.4GiB，音频帧生成稳定约16帧/秒。
- 完整生成162.4秒、48kHz、立体声WAV，总耗时168.85秒，生成在180秒上限前发出结束标记。
- 音频完整解码、非静音，RMS -14.58dBFS。此检查不等于主观听感或逐字歌词准确率验证。
- 原始默认缓存尝试保存在 `outputs/music-benchmark/heartmula-default-cache-result.json` 与相应日志；只终止过本任务推理进程，其他应用未停止。
