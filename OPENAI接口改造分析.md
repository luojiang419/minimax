# OpenAI-compatible 接口改造分析

## 结论

可以改造，而且当前架构非常适合做成 OpenAI-compatible 的异步视频生成接口。

当前项目已经具备核心基础：

- FastAPI 后端。
- 单任务队列。
- 创建任务后轮询状态。
- 完成后输出 MP4。
- 支持文本提示词、首帧参考图、尾帧参考图。
- 作品库可持久化记录输出文件。

建议不要把现有 Web API 直接替换掉，而是新增一层 `/v1/videos` 兼容适配器，让 Web 页面继续用 `/api/*`，开发者调用走 `/v1/*`。

## 官方接口形态参考

根据 OpenAI 官方文档，视频生成是异步流程：

1. `POST /v1/videos` 创建视频任务。
2. `GET /v1/videos/{video_id}` 轮询状态。
3. `GET /v1/videos/{video_id}/content` 下载完成后的 MP4。

官方文档还说明，图片参考图可通过 `multipart/form-data` 的 `input_reference` 上传；JSON 请求中则可用 `file_id` 或 `image_url`。

需要注意：截至本次查询，官方文档标注 Sora 2 Videos API 将在 `2026-09-24` 下线。因此这里建议做的是“OpenAI-compatible 本地接口”，而不是强绑定某个即将下线的官方视频模型能力。

## 建议端点设计

### 创建视频

```http
POST /v1/videos
Content-Type: multipart/form-data
Authorization: Bearer <LOCAL_API_KEY>
```

字段映射：

```text
model            -> 固定或校验为 minimax-h3-local
prompt           -> 当前 prompt
size             -> 映射到现有 resolution preset
seconds          -> 当前 duration
seed             -> 当前 seed，可选扩展字段
steps            -> 当前 steps，可选扩展字段
input_reference  -> 当前 first_frame
last_reference   -> 当前 last_frame，本地扩展字段，非 OpenAI 官方字段
```

返回建议：

```json
{
  "id": "video_xxx",
  "object": "video",
  "created_at": 1785860000,
  "status": "queued",
  "model": "minimax-h3-local",
  "progress": 0,
  "seconds": "2",
  "size": "608x352"
}
```

### 查询状态

```http
GET /v1/videos/{video_id}
Authorization: Bearer <LOCAL_API_KEY>
```

状态映射：

```text
queued  -> queued
running -> in_progress
done    -> completed
error   -> failed
```

完成后返回：

```json
{
  "id": "video_xxx",
  "object": "video",
  "created_at": 1785860000,
  "completed_at": 1785860120,
  "status": "completed",
  "model": "minimax-h3-local",
  "progress": 100,
  "seconds": "2",
  "size": "608x352",
  "elapsed_seconds": 120,
  "content_url": "/v1/videos/video_xxx/content"
}
```

### 下载视频

```http
GET /v1/videos/{video_id}/content
Authorization: Bearer <LOCAL_API_KEY>
```

直接返回 `video/mp4` 文件。

## 兼容边界

- 可以兼容 OpenAI 异步视频接口的主要调用形态。
- 可以让其他开发者用普通 HTTP、curl 或自定义 SDK 调用。
- 如果 OpenAI SDK 当前版本仍暴露 `client.videos.*`，理论上可通过 `base_url` 指向本地服务复用一部分调用方式。
- 尾帧参考图不是 OpenAI 官方 `input_reference` 标准字段，需要做成本地扩展字段。
- 当前没有真实进度条，只能返回 `0/50/100` 这类粗粒度进度；若要更像官方接口，需要后续接 ComfyUI WebSocket 进度。
- 当前没有 API Key 校验和限流；对外给开发者调用前应补上本地 token、请求大小限制、并发队列策略和错误码规范。

## 推荐实施顺序

1. 新增 `app/openai_compat.py`，集中放 `/v1/videos` 适配端点。
2. 给 `JobManager` 增加按输出文件返回内容的查询能力。
3. 增加可选 `LOCAL_API_KEY` 校验，不影响本地 Web 页面。
4. 增加尺寸映射函数：`608x352`、`736x416` 等尺寸和现有 preset 双向映射。
5. 加入最小接口测试：创建任务参数校验、状态映射、完成内容下载、鉴权失败。

## 是否建议本轮直接实现

不建议在没有确认的情况下直接实现。

原因是“OpenAI 接口”有两种可能意图：

- A. 完全仿官方 `/v1/videos`，方便接 OpenAI SDK 或已有调用代码。
- B. 只是做一个风格类似 OpenAI 的开发者 HTTP API，不追求 SDK 完全兼容。

这两个方向的字段、错误码、后续维护成本不同。建议确认后作为下一个独立模块实现。
