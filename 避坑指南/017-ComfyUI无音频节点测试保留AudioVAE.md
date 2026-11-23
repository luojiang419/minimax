# 017-ComfyUI无音频节点测试保留AudioVAE

生成时间：2026-08-06

## 问题
做 MiniMax H3 `no_audio` 测试时，不能把 `24` Audio VAELoader 一起删除。

## 现象
ComfyUI `/prompt` 返回 400：

```text
Prompt outputs failed validation
MiniMaxH3ReferenceToVideo 104:
Exception when validating inner node: '24'
```

## 原因
`MiniMaxH3ReferenceToVideo` 节点本身需要 `audio_vae` 输入参与内部校验/条件构建。所谓“无音频输出”只能跳过输出阶段的音频解码和音轨封装，不能删除 H3 条件节点依赖的 audio VAE。

## 正确做法
- 保留 `24` Audio VAELoader。
- 删除或跳过 `23` VAEDecodeAudio。
- 删除 `91` CreateVideo 的 `audio` 输入。

## 后续规避
后续测试无音频快速链路时，统一按“保留 audio_vae、跳过 VAEDecodeAudio、CreateVideo 不接 audio”的方式构造 prompt。
