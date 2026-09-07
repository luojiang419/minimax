# MiniMax H3 公网 API 文档

文档版本：v1.2  
最后验证：2026-08-17  
服务类型：MiniMax H3 文生视频 / 首尾帧生视频 / 多参考图片与视频生视频

## 1. 接入信息

| 项目 | 地址 |
|---|---|
| API 基础地址 | `http://115.231.35.105:7866` |
| Web 页面 | `http://115.231.35.105:7866/` |
| Swagger UI | `http://115.231.35.105:7866/docs` |
| OpenAPI 3.1 | `http://115.231.35.105:7866/openapi.json` |

所有 API 返回 JSON，图片下载和视频下载接口除外。

该公网地址将外部 `7866` 端口映射到服务端本机的 `7860` 端口。异地调用方只使用上表中的公网地址，不要请求服务端的 `127.0.0.1:7860`。

建议在代码中统一配置基础地址：

```text
MINIMAX_H3_BASE_URL=http://115.231.35.105:7866
```

### 1.1 当前安全状态

当前服务：

- 没有 API Key、Token 或登录鉴权。
- 没有调用频率限制或用户配额。
- 使用 HTTP，不是 HTTPS。
- 未启用跨域 CORS。

任何知道地址的人都可以提交 GPU 任务，并能调用取消、删除作品、释放模型缓存等接口。建议外部分发前增加 HTTPS、API Key、调用限流和来源 IP 白名单。

浏览器网页若与 API 不同源，通常会被 CORS 拦截。推荐由开发者自己的后端服务器调用本 API，或通过同源反向代理转发。

## 2. 推荐调用流程

```text
GET /api/config
       ↓
GET /api/status 和 /api/preflight
       ↓
POST /api/generate 或 /api/generate-upload
       ↓ 返回 job.id
GET /api/jobs/{job_id}，每 3-5 秒轮询
       ↓
status = done → GET /api/jobs/{job_id}/download
status = error/canceled → 停止轮询
```

提交任务成功时返回 HTTP 200，不是 202。任务会在后台队列中执行。

## 3. 生成模式

| `mode` | 说明 | 图片参数 |
|---|---|---|
| `keyframes` | 文生视频、首帧生视频、首尾帧生视频 | `first_frame`、`last_frame` 均可省略 |
| `references` | 多参考素材生视频 | `reference_images`、`reference_videos` 至少提供一种 |

参考图片使用 `<Picture 1>`、`<Picture 2>` 等标签；参考视频使用 `<Video 1>`、`<Video 2>` 等标签。视频内音轨会自动与同编号视频配对，并按 `<Audio N>` 提供给 H3。

## 4. 获取配置

### `GET /api/config`

获取服务器当前支持的分辨率和默认参数。调用方不要硬编码分辨率列表，应以本接口返回值为准。

```bash
curl "http://115.231.35.105:7866/api/config"
```

响应结构：

```json
{
  "resolutions": [
    "0.2MP 21:9 - 672x288",
    "0.3MP 21:9 - 896x384",
    "0.5MP 21:9 - 1120x480",
    "0.2MP 16:9 - 608x352",
    "0.3MP 16:9 - 736x416",
    "0.4MP 16:9 - 864x480",
    "0.5MP 16:9 - 960x544",
    "0.6MP 16:9 - 1056x608",
    "0.2MP 4:3 - 512x384",
    "0.3MP 4:3 - 640x480",
    "0.4MP 4:3 - 768x576",
    "Square 512x512",
    "0.2MP 3:4 - 384x512",
    "0.3MP 3:4 - 480x640",
    "0.4MP 3:4 - 576x768",
    "0.2MP 9:16 - 352x608",
    "0.3MP 9:16 - 416x736",
    "0.4MP 9:16 - 480x864"
  ],
  "defaults": {
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": 2,
    "steps": 12
  }
}
```

截至最后验证时间，该公网服务返回 18 个分辨率档位。服务重启或配置变更后列表可能变化，因此调用方应在启动时读取 `/api/config`，不要提交未出现在 `resolutions` 中的值。

## 5. 提交 JSON 生成任务

### `POST /api/generate`

请求类型：`application/json`

### 5.1 公共参数

| 字段 | 类型 | 必填 | 默认值 | 约束 |
|---|---|---:|---|---|
| `prompt` | string | 是 | - | 不能为空 |
| `mode` | string | 否 | `keyframes` | `keyframes` 或 `references` |
| `resolution` | string | 否 | `0.2MP 16:9 - 608x352` | 必须完全匹配 `/api/config` 返回值 |
| `duration` | number | 否 | `2` | 1-15 秒 |
| `steps` | integer | 否 | `12` | 不小于 4，无最高值限制；Turbo 模式固定为 8 |
| `seed` | integer/string/null | 否 | 随机 | 省略、空字符串、`random` 或负数时随机生成 |
| `first_frame` | string/object/null | 否 | `null` | 仅 `keyframes` 使用 |
| `last_frame` | string/object/null | 否 | `null` | 仅 `keyframes` 使用 |
| `reference_images` | array | 条件必填 | `[]` | `references` 模式最多 9 张，与参考视频至少提供一种 |
| `reference_videos` | array | 条件必填 | `[]` | `references` 模式最多 3 个，与参考图至少提供一种 |

### 5.2 纯文本生成示例

```bash
curl -X POST "http://115.231.35.105:7866/api/generate" \
  -H "Content-Type: application/json" \
  -d '{
    "mode": "keyframes",
    "prompt": "A small bird flies over a quiet lake at sunrise. Soft wind and distant water sounds.",
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": 3,
    "steps": 12,
    "seed": 123456
  }'
```

`keyframes` 模式不提供首尾帧时，就是纯文本生成视频。

### 5.3 JSON 图片对象格式

图片支持以下对象字段别名：

```json
{
  "filename": "reference.png",
  "base64": "iVBORw0KGgoAAA..."
}
```

- 文件名可使用 `filename` 或 `name`。
- 图片内容可使用 `data`、`base64` 或 `content`。
- 内容可以是纯 Base64，也可以是完整 Data URL。
- 支持 `png`、`jpg`、`jpeg`、`webp`。
- 每张图片最大 20MB。

也可直接传 Data URL 字符串：

```json
"data:image/png;base64,iVBORw0KGgoAAA..."
```

### 5.4 首尾帧示例

```json
{
  "mode": "references",
  "prompt": "The camera slowly pushes forward as daylight changes into a neon night scene.",
  "resolution": "0.2MP 16:9 - 608x352",
  "duration": 5,
  "steps": 16,
  "seed": 123456,
  "first_frame": {
    "filename": "first.png",
    "base64": "<FIRST_IMAGE_BASE64>"
  },
  "last_frame": {
    "filename": "last.png",
    "base64": "<LAST_IMAGE_BASE64>"
  }
}
```

### 5.5 多参考图示例

```json
{
  "mode": "references",
  "prompt": "<Picture 1> 中的角色穿着 <Picture 2> 中的服装走进雨夜街道，镜头缓慢跟拍。Audio: rain, footsteps and distant traffic.",
  "resolution": "0.2MP 16:9 - 608x352",
  "duration": 5,
  "steps": 16,
  "seed": 123456,
  "reference_images": [
    {
      "filename": "character.png",
      "base64": "<PICTURE_1_BASE64>"
    },
    {
      "filename": "clothes.jpg",
      "base64": "<PICTURE_2_BASE64>"
    }
  ]
}
```

### 5.6 JSON 参考视频格式与示例

参考视频对象支持以下字段别名：

```json
{
  "filename": "motion.mp4",
  "base64": "AAAAIGZ0eXBpc29t..."
}
```

- 文件名可使用 `filename` 或 `name`。
- 视频内容可使用 `data`、`base64` 或 `content`。
- 内容可以是纯 Base64，也可以是 `data:video/mp4;base64,...` 或 `data:video/quicktime;base64,...`。
- 支持 `mp4`、`mov`，每个最大 50MB，时长必须为 2-15 秒，最多 3 个。
- 非 24 FPS 视频会在服务端自动转码为 24 FPS。

```json
{
  "mode": "references",
  "prompt": "让 <Picture 1> 中的角色严格参考 <Video 1> 的动作、镜头移动和节奏。保留 <Audio 1> 的节拍。",
  "resolution": "0.2MP 16:9 - 608x352",
  "duration": 5,
  "steps": 16,
  "reference_images": [
    {
      "filename": "character.png",
      "base64": "<PICTURE_BASE64>"
    }
  ],
  "reference_videos": [
    {
      "filename": "motion.mp4",
      "base64": "<VIDEO_BASE64>"
    }
  ]
}
```

## 6. 使用 multipart 上传图片

### `POST /api/generate-upload`

请求类型：`multipart/form-data`

| 字段 | 类型 | 必填 | 说明 |
|---|---|---:|---|
| `prompt` | text | 是 | 提示词 |
| `mode` | text | 否 | `keyframes` 或 `references` |
| `resolution` | text | 否 | `/api/config` 中的完整预设名称 |
| `duration` | number | 否 | 1-15 |
| `steps` | integer | 否 | 不小于 4，无最高值限制；Turbo 模式固定为 8 |
| `seed` | text | 否 | 留空时随机 |
| `first_frame` | file | 否 | 首帧图片 |
| `last_frame` | file | 否 | 尾帧图片 |
| `reference_images` | file[] | 条件必填 | 同名字段重复上传，最多 9 张 |
| `reference_videos` | file[] | 条件必填 | 同名字段重复上传，最多 3 个；MP4/MOV，2-15 秒，单个最大 50MB |

### 6.1 首尾帧 cURL 示例

```bash
curl -X POST "http://115.231.35.105:7866/api/generate-upload" \
  -F "mode=keyframes" \
  -F "prompt=The subject turns toward the camera while the city lights gradually appear." \
  -F "resolution=0.2MP 16:9 - 608x352" \
  -F "duration=5" \
  -F "steps=16" \
  -F "seed=123456" \
  -F "first_frame=@./first.png" \
  -F "last_frame=@./last.png"
```

### 6.2 多参考图 cURL 示例

```bash
curl -X POST "http://115.231.35.105:7866/api/generate-upload" \
  -F "mode=references" \
  -F "prompt=<Picture 1> 中的角色拿起 <Picture 2> 中的产品。Audio: soft room tone and a clear mechanical click." \
  -F "resolution=0.2MP 16:9 - 608x352" \
  -F "duration=4" \
  -F "steps=16" \
  -F "reference_images=@./character.png" \
  -F "reference_images=@./product.png"
```

### 6.3 参考图片与视频混合上传

```bash
curl -X POST "http://115.231.35.105:7866/api/generate-upload" \
  -F "mode=references" \
  -F "prompt=让 <Picture 1> 中的人物参考 <Video 1> 的动作与运镜；视频内音轨作为 <Audio 1> 的声音参考。" \
  -F "resolution=0.2MP 16:9 - 608x352" \
  -F "duration=5" \
  -F "steps=16" \
  -F "reference_images=@./character.png" \
  -F "reference_videos=@./motion.mp4"
```

只上传参考视频也有效，但 `references` 模式下参考图片和参考视频不能同时为空。

## 7. 任务响应与轮询

### 7.1 提交任务响应

`POST /api/generate` 和 `POST /api/generate-upload` 返回相同的 Job 结构：

```json
{
  "id": "bcd52ca3-3ab4-4dbc-aafd-b8d09798d450",
  "status": "queued",
  "message": "等待开始",
  "created_at": 1786195000.12,
  "started_at": null,
  "updated_at": 1786195000.12,
  "output": null,
  "error": null,
  "completed_at": null,
  "elapsed_seconds": null,
  "mode": "keyframes",
  "prompt": "...",
  "resolution": "0.2MP 16:9 - 608x352",
  "duration": 3,
  "steps": 12,
  "seed": 123456,
  "first_frame": null,
  "last_frame": null,
  "reference_images": [],
  "reference_videos": ["h3_refs/video_xxx_24fps.mp4"]
}
```

### 7.2 Job 字段

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | string | 任务 UUID |
| `status` | string | `queued`、`running`、`done`、`error`、`canceled` |
| `message` | string | 中文状态说明 |
| `created_at` | number | Unix 秒级时间戳，可能包含小数 |
| `started_at` | number/null | 开始时间 |
| `updated_at` | number | 最近更新时间 |
| `completed_at` | number/null | 完成时间 |
| `elapsed_seconds` | number/null | 实际生成耗时 |
| `output` | string/null | 完成后的视频相对 URL |
| `error` | string/null | 首行错误信息 |
| `seed` | integer | 最终使用的随机种子 |
| `acceleration_mode` | string/null | 提交时固定的加速方案：`standard`、`sage_attention`、`turbo_8step`、`turbo_8step_sage`；旧记录为 null，不能由 steps=8 推断 Turbo |
| `first_frame` | string/null | 首帧参考图归档路径 |
| `last_frame` | string/null | 尾帧参考图归档路径 |
| `reference_images` | array | 参考图片归档路径，按 `<Picture N>` 顺序排列 |
| `reference_videos` | array | 参考视频归档路径，按 `<Video N>` 顺序排列 |

### 7.3 查询单个任务

### `GET /api/jobs/{job_id}`

```bash
curl "http://115.231.35.105:7866/api/jobs/<JOB_ID>"
```

除 Job 字段外，还会返回：

```json
{
  "queue_position": 0,
  "jobs_ahead": 0,
  "queued_count": 0,
  "running_count": 1,
  "run_seconds": 63.4,
  "warning": null
}
```

- `queue_position=0` 表示正在运行。
- 排队任务从 1 开始计数。
- 运行超过约 20 分钟时，`warning.kind` 可能为 `long_running`。
- 任务不存在返回 404。
- 任务记录保存在 SQLite；普通 Web 服务重启后仍可使用原 `job_id` 查询。

完成响应示例：

```json
{
  "id": "bcd52ca3-3ab4-4dbc-aafd-b8d09798d450",
  "status": "done",
  "message": "生成完成",
  "output": "/outputs/2c608f6b-9561-4d28-9c62-a311af95be8e.mp4",
  "error": null,
  "elapsed_seconds": 170.2
}
```

推荐直接使用任务 ID 下载：

```bash
curl -L \
  "http://115.231.35.105:7866/api/jobs/<JOB_ID>/download" \
  -o result.mp4
```

也可以继续使用响应中的完整视频 URL：

```text
http://115.231.35.105:7866/outputs/2c608f6b-9561-4d28-9c62-a311af95be8e.mp4
```

### 7.4 查询历史任务

### `GET /api/job-history`

| 查询参数 | 默认 | 约束 |
|---|---:|---|
| `offset` | 0 | 不得小于 0 |
| `limit` | 100 | 1-100 |
| `status` | 空 | 可选：`queued`、`running`、`done`、`error`、`canceled` |
| `order` | `desc` | `asc` 或 `desc` |

```bash
curl "http://115.231.35.105:7866/api/job-history?offset=0&limit=100&status=done&order=desc"
```

响应包含 `items`、`total`、`next_offset` 和 `has_more`。最近 200 条旧作品保留原始任务 ID；更早但仍有视频文件的历史记录使用稳定的 `file:<filename>` ID，同样可以查询和下载。

### 7.5 查询全部活动任务

### `GET /api/jobs`

只返回 `queued` 和 `running` 任务：

```json
{
  "items": [
    {
      "id": "...",
      "status": "running",
      "queue_position": 0,
      "jobs_ahead": 0,
      "run_seconds": 63.4
    }
  ]
}
```

### 7.6 取消任务

### `DELETE /api/jobs/{job_id}`

```bash
curl -X DELETE "http://115.231.35.105:7866/api/jobs/<JOB_ID>"
```

重要行为：

- 排队中的任务会被标记为 `canceled`，到达执行器时直接跳过。
- 已经提交给 ComfyUI 的运行中任务会被标记为 `canceled`，但底层 GPU 计算不会被立即中断。
- 已经是 `done`、`error` 或 `canceled` 的任务会原样返回。
- 任务不存在返回 404。

## 8. Python 完整调用示例

依赖：

```bash
pip install requests
```

```python
import time
from urllib.parse import urljoin

import requests

BASE_URL = "http://115.231.35.105:7866"

payload = {
    "mode": "keyframes",
    "prompt": (
        "A quiet cinematic lake at sunrise, a bird crosses the frame. "
        "Audio: soft wind, distant water and subtle wing beats."
    ),
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": 3,
    "steps": 12,
    "seed": 123456,
}

response = requests.post(
    f"{BASE_URL}/api/generate",
    json=payload,
    timeout=60,
)
response.raise_for_status()
job = response.json()
job_id = job["id"]

while True:
    response = requests.get(
        f"{BASE_URL}/api/jobs/{job_id}",
        timeout=30,
    )
    response.raise_for_status()
    job = response.json()

    print(job["status"], job.get("message"), job.get("run_seconds"))

    if job["status"] == "done":
        video_url = urljoin(BASE_URL, job["output"])
        print("video:", video_url)
        break
    if job["status"] in {"error", "canceled"}:
        raise RuntimeError(job.get("error") or job.get("message"))

    time.sleep(5)
```

### Python 多参考图上传

```python
import requests

BASE_URL = "http://115.231.35.105:7866"

data = {
    "mode": "references",
    "prompt": "<Picture 1> 中的角色拿起 <Picture 2> 中的产品。Audio: room tone and a mechanical click.",
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": "4",
    "steps": "16",
    "seed": "123456",
}

with open("character.png", "rb") as image_1, open("product.png", "rb") as image_2:
    files = [
        ("reference_images", ("character.png", image_1, "image/png")),
        ("reference_images", ("product.png", image_2, "image/png")),
    ]
    response = requests.post(
        f"{BASE_URL}/api/generate-upload",
        data=data,
        files=files,
        timeout=120,
    )

response.raise_for_status()
print(response.json())
```

### Python 参考视频上传

```python
import requests

BASE_URL = "http://115.231.35.105:7866"

data = {
    "mode": "references",
    "prompt": "让 <Picture 1> 中的人物参考 <Video 1> 的动作和镜头节奏。",
    "resolution": "0.2MP 16:9 - 608x352",
    "duration": "5",
    "steps": "16",
}

with open("character.png", "rb") as image, open("motion.mp4", "rb") as video:
    files = [
        ("reference_images", ("character.png", image, "image/png")),
        ("reference_videos", ("motion.mp4", video, "video/mp4")),
    ]
    response = requests.post(
        f"{BASE_URL}/api/generate-upload",
        data=data,
        files=files,
        timeout=180,
    )

response.raise_for_status()
print(response.json())
```

## 9. JavaScript 调用示例

适用于 Node.js 服务端，或经过同源反向代理的浏览器页面：

```javascript
const baseUrl = "http://115.231.35.105:7866";

const response = await fetch(`${baseUrl}/api/generate`, {
  method: "POST",
  headers: { "Content-Type": "application/json" },
  body: JSON.stringify({
    mode: "keyframes",
    prompt: "A cinematic sunrise above a quiet lake. Audio: wind and distant water.",
    resolution: "0.2MP 16:9 - 608x352",
    duration: 3,
    steps: 12,
    seed: 123456,
  }),
});

if (!response.ok) {
  throw new Error(await response.text());
}

const job = await response.json();
console.log(job.id);
```

浏览器从其他域名直接请求当前 API 会遇到 CORS 限制。

## 10. 服务与资源状态

### `GET /api/status`

```json
{
  "ready": true,
  "backend": {
    "ready": true,
    "state": "ready",
    "message": "ComfyUI 已就绪"
  },
  "h3_nodes": {
    "ok": true,
    "missing": [],
    "sage_attention_enabled": false,
    "sage_attention_ready": false
  },
  "queue": {
    "queued_count": 0,
    "running_count": 1,
    "unlimited_waiting": true
  },
  "works_count": 4
}
```

只有 `ready=true` 且 `h3_nodes.ok=true` 时，才建议提交任务。

### `GET /api/resources`

返回 CPU、内存、磁盘和 NVIDIA GPU 状态：

以下数值仅用于展示响应结构，资源占用会随运行状态变化：

```json
{
  "cpu": { "percent": 20.1 },
  "memory": {
    "percent": 38.7,
    "used_gb": 36.5,
    "available_gb": 57.8,
    "total_gb": 94.3
  },
  "disk": {
    "percent": 0.2,
    "used_gb": 0.1,
    "total_gb": 78.6
  },
  "gpu": [
    {
      "name": "NVIDIA GeForce RTX 4070 Ti SUPER",
      "percent": 3.0,
      "memory_percent": 63.7,
      "memory_used_gb": 11.3,
      "memory_free_gb": 4.6,
      "memory_total_gb": 16.0,
      "temperature": 43.0
    }
  ]
}
```

### `GET /api/preflight`

生成前资源风险检查：

```json
{
  "ok": true,
  "level": "ok",
  "summary": "当前资源状态正常，可以开始生成",
  "reasons": [],
  "actions": ["continue"],
  "competitors": [],
  "resources": {}
}
```

`level` 可能是 `ok`、`warn`、`danger`。出现 `warn` 或 `danger` 时，调用方应向用户展示 `reasons`，不要自动忽略。

## 11. 作品和视频

### 11.1 最近作品元数据

### `GET /api/works`

最多保留最近 200 条作品元数据：

```json
{
  "items": [
    {
      "id": "...",
      "output": "/outputs/example.mp4",
      "filename": "example.mp4",
      "prompt": "...",
      "resolution": "0.2MP 16:9 - 608x352",
      "duration": 4,
      "steps": 16,
      "seed": 123456,
      "mode": "references",
      "reference_images": ["h3_refs/ref_xxx.png"],
      "reference_videos": ["h3_refs/video_xxx_24fps.mp4"],
      "created_at": 1786195000.12,
      "completed_at": 1786195170.33,
      "elapsed_seconds": 170.21
    }
  ]
}
```

### 11.2 全量视频分页

### `GET /api/videos`

| 查询参数 | 默认 | 约束 |
|---|---:|---|
| `offset` | 0 | 不得小于 0 |
| `limit` | 100 | 1-100 |
| `order` | `desc` | `asc` 或 `desc` |

```bash
curl "http://115.231.35.105:7866/api/videos?offset=0&limit=100&order=desc"
```

响应：

```json
{
  "items": [],
  "total": 4,
  "offset": 0,
  "limit": 100,
  "next_offset": 4,
  "has_more": false,
  "order": "desc"
}
```

全量接口直接扫描视频目录。早于作品元数据索引的视频可能只有文件名、时间和 `has_metadata=false`。

### 11.3 删除作品

### `DELETE /api/works/{work_id}`

```bash
curl -X DELETE "http://115.231.35.105:7866/api/works/<WORK_ID>"
```

成功：

```json
{ "ok": true }
```

警告：该操作会从作品索引删除记录，并永久删除对应的视频文件。无法恢复。仅能删除仍存在于最近 200 条作品索引中的作品。

### 11.4 下载视频

优先按任务 ID 下载：

### `GET /api/jobs/{job_id}/download`

```bash
curl -L \
  "http://115.231.35.105:7866/api/jobs/<JOB_ID>/download" \
  -o result.mp4
```

- 任务不存在返回 404。
- 任务尚未生成输出返回 409。
- 任务记录存在但视频文件已删除返回 410。

已知文件名时仍兼容直接下载：

### `GET /outputs/{filename}`

```bash
curl -L \
  "http://115.231.35.105:7866/outputs/example.mp4" \
  -o example.mp4
```

## 12. 参考素材回读

### `GET /api/reference-input/{image_path}`

仅允许读取 `h3_refs/` 下的 `png`、`jpg`、`jpeg`、`webp`、`mp4`、`mov`：

```text
GET /api/reference-input/h3_refs/ref_xxx.png
GET /api/reference-input/h3_refs/video_xxx_24fps.mp4
```

素材路径来自 Job 或作品记录中的 `first_frame`、`last_frame`、`reference_images`、`reference_videos`。

## 13. 管理接口

下列接口不建议暴露给普通调用方。

### `POST /api/comfy/start`

确保 ComfyUI 后端启动并检查 H3 节点。

可能返回：

- 200：后端可用。
- 409：后端状态冲突或缺少所需节点。
- 502：ComfyUI 启动或通信失败。

### `POST /api/comfy/free`

请求 ComfyUI 卸载模型并释放显存缓存。

- 当前有运行中的 Web 任务时返回 409。
- 成功时返回 200。
- 后端通信失败时返回 502。

释放缓存会影响后续任务的首次加载耗时。

## 14. 错误格式

业务错误通常返回：

```json
{
  "detail": "提示词不能为空"
}
```

| HTTP 状态码 | 含义 |
|---:|---|
| 200 | 请求成功或任务已进入队列 |
| 400 | 业务参数错误、图片无效、分页参数错误 |
| 404 | 任务、作品、参考图不存在 |
| 409 | 后端状态冲突，例如任务未完成或生成中释放缓存 |
| 410 | 任务记录存在，但对应视频文件已经被删除 |
| 422 | FastAPI 请求结构错误，例如 multipart 缺少 `prompt` |
| 502 | ComfyUI 启动或通信失败 |

建议调用方始终读取非 2xx 响应的 JSON `detail`，同时保留原始响应文本作为日志。

## 15. 队列与生命周期说明

- Web 端采用单工作线程，任务串行执行。
- 可以无限排队，但调用方应自行限制提交频率。
- 单次内部生成等待上限约 7200 秒。
- 当前没有 webhook 或回调接口，必须轮询 Job。
- 当前没有幂等键；重复提交会创建多个独立任务。
- Job 创建后立即写入 `outputs/jobs.sqlite3`，所有状态变化都会持久化。
- Web 服务重启后旧 Job ID 仍可查询；重启前尚未完成的内存队列任务会变为带明确原因的 `error`。
- `GET /api/job-history` 可分页查询完整 SQLite 任务历史。
- `GET /api/jobs/{job_id}/download` 可只凭任务 ID 补下载。
- `/api/works` 仍只保留最近 200 条作品元数据，`/api/videos` 可分页读取全量视频文件；启动时会把它们迁移到 SQLite 历史。

## 16. 接入建议

正式提供给多名开发者前，建议至少增加：

1. HTTPS 域名。
2. API Key 鉴权。
3. 按 Key 的调用频率与并发限制。
4. 生成任务配额和审计日志。
5. 管理接口与普通生成接口分权。
6. 浏览器接入所需的精确 CORS 白名单。
7. 幂等键与重复提交保护。

当前版本更适合作为受信任开发者之间的测试 API，不建议直接作为无保护的公开生产接口。
