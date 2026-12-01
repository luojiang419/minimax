# 池袋 Moody GPU 视频处理

[CODEX_LONG_TASK_CONTINUE_V3]

- **当前状态** CUDA Lanczos 放大和 RIFE 4.9 已接入池袋正式超分。当前实例的 NVDEC 和 NVENC 实调被拒绝，视频解码、编码仍由现有媒体链路处理。
- **下一步** 需要可用的 NVIDIA 视频编解码设备，才能验收完整 GPU 编解码链路。
- **TODO** 当前节点的 CUDA 画面计算已验收。硬件编解码等待节点资源条件变化。
- **最近验证** 工作台真实任务从 608×352、24 fps 输出 1064×616、48 fps，全片解码，核验公开下载 SHA 和 AAC 封包。
- **分支** `feat/moody-gpu-video`，基线 `b49ccdcc`。
- **阻塞** 池袋 CUDA 计算可用，FFmpeg 与 NVIDIA SDK 的 NVDEC 返回 CUDA_ERROR_NO_DEVICE，NVENC 返回 unsupported device。

## 实现与验收

- 新的 `MiniMaxMoodyGPU` 在 CUDA 上先做可分离 Lanczos，再复用已校验的 RIFE 4.9 权重补帧。使用上游权重映射匹配 IFNet 架构版本，保留相邻帧的 CUDA 中间结果。用户原有 GPU 队列负责调度。
- 池袋 RTX 4090（`cuda:0`）运行记录确认 Lanczos 与 RIFE。真实任务 ID `ead6e601-2573-4498-831c-8ba32cd3d768`，由 56 帧输出 111 帧。原速 AAC 保留帧的封包哈希与原片逐包一致，原片未改动，原引擎设置在试片提交后恢复。
- 公开成片下载和解码通过，SHA-256 为 `09dd6a49093f0349232d434acdc1cd06485ab7a42f83bf0ed4e11d157628ed0b`。
- 正式节点在空闲时滚动重启 API 与 ComfyUI。回滚备份位于 `outputs/runtime/moody-cuda-before-20261201-093510`。源码 33 项回归通过，Linux 标准候选包核对实际节点、应用入口和启动脚本。
- 变速时仍由 FFmpeg 处理音轨。NVDEC/NVENC 调试不引入正式节点依赖。

## 客户端超分显示并行分析

- 云端存在两条可下载的 Moody 衍生片，作品接口返回 `isUpscaleVariant:false`、原片 `has_upscaled:false`，超分筛选为空。历史和任务详情未关联这些手动任务，本地归档使用 `node-<hash>.mp4` 后也失去了可用文件名线索。
- 云端应持久化手动、自动、批量和协作超分的状态及输出，与原任务和原作品建立结构化关联。作品接口先打标并关联，再分页和过滤。客户端按来源和原片 ID 保存相同字段，用于角标、任务进度及媒体回读。
- 历史文件在同一节点按原片规范文件名匹配包括 Moody 在内的现有衍生命名，下载或本地校验可用后再回填。保留不同超分结果及已有有效缓存。显示部分本轮完成定位与方案分析。
