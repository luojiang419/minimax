# 工作台局域网 API 调用文档

更新时间：2026-10-18。适用版本：工作台 **0.4.131**，按当前项目代码核对。本文包含 H3 视频、Qwen Image 2.1 图片、任务查询、下载、超分及克隆接口入口，可单独交付开发者。

服务器搭建、依赖版本与模型清单见 [云服务器部署方法](云服务器部署方法.md)，其中列明 Ubuntu／Debian 的当前支持边界。

## 1. 接入地址

将以下 `192.168.0.24` 替换为服务电脑的实际局域网 IPv4；端口以工作台服务状态为准。

| 用途 | 基础地址／路径 |
| --- | --- |
| H3 视频、作品、克隆、超分 | `http://192.168.0.24:7860` |
| Qwen 图片（推荐新接入） | `http://192.168.0.24:7860/qwen` |
| Qwen 旧客户端兼容入口 | `http://192.168.0.24:8193`，仅在兼容端口成功启用时有效 |
| 主服务 Swagger／OpenAPI | `/docs`、`/openapi.json`，相对于 7860 根地址 |
| Qwen Swagger／OpenAPI | `/qwen/docs`、`/qwen/openapi.json`，相对于 7860 根地址 |

Qwen 使用 OpenAI SDK 时，`base_url` 填 `http://192.168.0.24:7860/qwen/v1`，或已启用的 `http://192.168.0.24:8193/v1`。8193 不提供管理页和接口文档。8192 仅供服务电脑本机兼容管理，不能用作局域网入口。

**路径不能混用：**7860 根地址的 `/api/jobs` 是 H3 视频任务；7860 的 `/qwen/api/jobs` 和 8193 的 `/api/jobs` 才是 Qwen 图片任务。

### 启动和连通性

正常启动工作台即可；源码环境可运行 `scripts/start_web.ps1`，该脚本设置 `MINIMAX_WEB_HOST=0.0.0.0`。其他启动方式需确认外部监听已开启，配置默认值本身是 `127.0.0.1`。`0.0.0.0` 是监听地址，客户端应使用实际 IPv4。Windows 防火墙须允许所用端口，访客 Wi-Fi／AP 隔离可能阻断互访。

默认 Web 端口 7860；端口占用时可能自动分配其他端口。查看工作台服务状态、启动日志或服务目录下 `outputs/runtime/service-endpoints.json` 的 `web_port`；不要把 8188 ComfyUI 端口作为应用 API。

```powershell
$baseUrl = "http://192.168.0.24:7860"
Invoke-RestMethod "$baseUrl/api/node-info"
Invoke-RestMethod "$baseUrl/api/config"
```

`GET /api/node-info` 返回 `api="minimax-compute-node"`、`version=1`，以及 `capabilities`：`h3`、`clone`、`works`、`upscale`、`image-studio`。

### 鉴权与浏览器调用

- **H3 视频、克隆和超分接口当前没有统一 API Key 鉴权**，仅向受信任网络开放。
- Qwen 外部应用统一携带 `Authorization: Bearer <API_KEY>`；在服务电脑工作台的“设置 → Qwen 2.1 API Key”创建和分发。8193 始终要求 Key；主端口图片接口在启用／迁移 Key 后要求外部请求携带 Key。本机管理员无需填写 Key。
- 图片查询、原图下载和参考图下载也携带同一 Key。返回的 URL 不含访问凭证；不能假定直接放入普通 `<img src>` 就能通过认证，可由后端代理或带 Header 的 fetch 下载后创建 Blob URL。
- API Key 仅能访问自己创建或迁移归属的图片与任务，越权资源返回 404。Key 管理仅限本机，局域网请求返回 403；8193 不开放管理接口。
- 主服务 CORS 默认仅允许桌面工作台来源。自建网页建议经同源后端代理访问；Qwen 兼容子应用可在启动前使用 `QWEN_IMAGE_CORS_ORIGINS` 设置允许的来源，以逗号分隔。Python、服务端和 curl 调用不受浏览器 CORS 限制。

## 2. H3 视频生成

### 2.1 调用流程

1. `GET /api/config` 获取 `resolutions`、`defaults` 和当前加速设置，分辨率必须原样选自返回列表。
2. `POST /api/generate` 发送 JSON，或 `POST /api/generate-upload` 上传文件。成功 HTTP 200，返回后台任务对象及 `id`。
3. 每 3～5 秒请求 `GET /api/jobs/{job_id}`；`done` 成功，`error`／`canceled` 终止。
4. `GET /api/jobs/{job_id}/download` 下载成片；或使用任务返回的相对 `output` 路径访问视频。

### 2.2 公共参数

| 字段 | 类型／默认 | 说明 |
| --- | --- | --- |
| `prompt` | string，必填 | 非空提示词；生成接口直接使用该提示词，不自动调用提示词优化接口 |
| `mode` | string，`keyframes` | `keyframes` 文生视频／首尾帧；`references` 多参考 |
| `resolution` | string，`0.2MP 16:9 - 608x352` | 选自 `/api/config.resolutions` |
| `duration` | number，2 | 1～15 秒；按模型帧数规则对齐，实际成片时长可能有小幅差异 |
| `steps` | integer，12 | 至少 4；实际使用 Turbo 时固定 8 步；多参考或显存保护可能切换加速方案，以任务返回值为准 |
| `seed` | integer／空 | 省略、null、空字符串、`random` 或负数时随机；建议显式种子使用 0～2^63-1 |
| `first_frame`、`last_frame` | 图片，可选 | `keyframes` 使用的首帧、尾帧 |
| `reference_model` | string，`ref2va` | 多参考权重：`ref2va`／`fl2va`；深度控制必须为 `ref2va` |
| `reference_images` | 图片数组，可选 | 最多 9 张，每张 20MiB |
| `reference_videos` | 视频数组，可选 | 最多 3 个，每个 50MiB，单个 2～15 秒 |
| `reference_audios` | 音频数组，可选 | 最多 3 个，每个 50MiB；扩展名 mp3、wav、m4a、aac、flac、ogg |
| `user_brief` | string，可选 | 保存用户原始需求，最多保留 10000 字符 |
| `prompt_plan` | object，可选 | 提示词规划元数据；multipart 中传 JSON 字符串，须为对象且不超过 50000 字符 |

`references` 至少提供图片、视频、音频中的一种，可仅使用参考音频。图片按提交顺序以 `<Picture 1>`、`<Picture 2>` 引用，视频以 `<Video 1>` 等引用。

JSON 素材支持完整 Data URL，或 `{"filename":"ref.png","base64":"..."}` 对象。`data`、`content` 也可替代对象中的 `base64`。不要传客户端电脑的文件路径或假定服务器会自动下载任意 HTTP URL；客户端本地素材推荐走上传接口。

服务可能因显存保护自动降低实际分辨率。以返回的 `resolution`、`requested_resolution`、`resolution_adjustment`、`steps`、`acceleration_mode` 为准。

### 2.3 可运行的 Python 文生视频示例

客户端安装 `requests`：`python -m pip install requests`。以下代码带 2 小时客户端等待上限，该上限不是服务端的任务超时。

```python
import time
from pathlib import Path
import requests

BASE = "http://192.168.0.24:7860"

def checked(response):
    response.raise_for_status()
    return response.json()

config = checked(requests.get(f"{BASE}/api/config", timeout=30))
job = checked(requests.post(f"{BASE}/api/generate", json={
    "mode": "keyframes",
    "prompt": "一只小鸟掠过清晨的湖面，镜头缓慢跟随，风声和水声。",
    "resolution": config["defaults"]["resolution"],
    "duration": 3,
    "steps": 12,
    "seed": 42,
}, timeout=60))
job_id = job["id"]
deadline = time.monotonic() + 7200
while time.monotonic() < deadline:
    job = checked(requests.get(f"{BASE}/api/jobs/{job_id}", timeout=30))
    print(job["status"], job.get("progress"), job.get("message"))
    if job["status"] == "done":
        with requests.get(f"{BASE}/api/jobs/{job_id}/download",
                          stream=True, timeout=300) as response:
            response.raise_for_status()
            with Path("result.mp4").open("wb") as output:
                for chunk in response.iter_content(1024 * 1024):
                    output.write(chunk)
        break
    if job["status"] in {"error", "canceled"}:
        raise RuntimeError(job.get("error") or job.get("message"))
    time.sleep(3)
else:
    raise TimeoutError(f"客户端停止等待，服务端任务可能仍在执行：{job_id}")
```

### 2.4 上传首尾帧、多参考素材

PowerShell 请使用 `curl.exe`，避免 `curl` 别名差异。multipart 的 Content-Type 边界由客户端生成，不手工设置。

```powershell
curl.exe -X POST "http://192.168.0.24:7860/api/generate-upload" `
  -F "mode=keyframes" `
  -F "prompt=镜头缓慢靠近人物，微风吹动衣角，环境风声。" `
  -F "duration=3" -F "steps=12" `
  -F "first_frame=@C:\media\first.png" `
  -F "last_frame=@C:\media\last.png"
```

仅首帧时删去 `last_frame`；纯文本时不传首尾帧。多参考素材重复对应字段，顺序保留：

```powershell
curl.exe -X POST "http://192.168.0.24:7860/api/generate-upload" `
  -F "mode=references" -F "reference_model=ref2va" `
  -F "prompt=<Picture 1>中的人物走进<Picture 2>中的场景，参考<Video 1>的运动节奏。" `
  -F "duration=5" -F "steps=12" `
  -F "reference_images=@C:\media\person.png" `
  -F "reference_images=@C:\media\scene.png" `
  -F "reference_videos=@C:\media\motion.mp4" `
  -F "reference_audios=@C:\media\voice.wav"
```

### 2.5 深度结构控制（JSON 接口）

以下字段仅在 `POST /api/generate` JSON 中接收；当前 `/api/generate-upload` 未声明它们，不要通过 multipart 提交并期待生效。

| 字段 | 约束 |
| --- | --- |
| `depth_control` | boolean，默认 false |
| `control_video` | 开启时必填，独立且已对齐的控制视频，素材格式同 JSON 参考视频 |
| `control_strength` | number，0.5～2.0，默认 1.0 |

必须同时设 `mode="references"`、`reference_model="ref2va"`，并提供至少一种普通参考素材；`control_video` 不替代 `reference_images`／`reference_videos`／`reference_audios`。关闭深度控制时不允许传控制视频。

### 2.6 任务状态与返回字段

提交和详情返回任务对象，常用字段如下；字段可能为 null，客户端应容忍新增字段。

| 字段 | 含义 |
| --- | --- |
| `id` | 字符串任务 ID |
| `status` | `queued`／`running`／`done`／`error`／`canceled` |
| `message`、`error` | 当前说明和错误；详情查询中的 error 仅返回首行 |
| `progress` | 视频进度整数，默认 0；不能代替终态判断 |
| `output` | 成功后的相对 URL，例如 `/outputs/xxx.mp4`；拼接服务根地址 |
| `created_at`、`started_at`、`completed_at`、`updated_at` | Unix 时间戳（秒），部分字段可空 |
| `elapsed_seconds` | 保存的任务耗时，可空 |
| `queue_position` | 详情额外字段：排队从 1 起、执行中为 0、终态或非内存任务可空 |
| `jobs_ahead`、`queued_count`、`running_count` | 详情额外字段：前方任务数及队列统计 |
| `run_seconds`、`warning` | 详情额外字段：执行耗时及软告警，可空；告警不代表任务失败 |

取消：`DELETE /api/jobs/{job_id}`，返回任务对象。已结束的任务保持原终态；取消不等于删除已生成文件。

任务记录持久化；服务重启时未完成的视频任务会标记为 `error`，不会自动恢复推理。超时／断线后先保存 ID 并查询任务，不要无条件重提。

## 3. Qwen Image 2.1 图片生成

以下示例统一使用 **Qwen 基础地址** `http://192.168.0.24:7860/qwen`；已启用兼容端口时可直接替换为 `http://192.168.0.24:8193`，后续路径不变。

### 3.1 模型与参数

`GET /v1/models` 查询模型。当前 ID 为 `qwen-image-2.1-UC-Q6_K.gguf`，也接受 `qwen-image-2.1`、`qwen-image-2.1-uncensored`。

| 字段 | 说明 |
| --- | --- |
| `prompt` | 必填，非空，最长 12000 字符 |
| `model` | 可省略，默认当前 Qwen 模型 |
| `size` | 默认 `1024x1024`；宽高各 64～4096，最大比例 4:1；支持 `auto` |
| `n` | 1～8，默认 1 |
| `steps` | 可选，1～80；显式填写优先于 quality |
| `quality` | 无 steps 时：low=12、medium=20、high=40、auto=25（默认） |
| `seed` | 可选，0～2^63-1；批量逐张加一，整个批次不得越界 |
| `response_format` | 同步响应为 `url`（默认）或 `b64_json` |
| `image` | JSON 可传一张 Data URL 或 Data URL 数组；最多 20 张，每张 24MiB、1600 万像素 |
| `mask` | JSON Data URL 或 edits 的文件字段；需同时提供参考图，白色编辑、黑色保留，边界轻度羽化；全黑返回 422 |
| `transparent` | boolean，默认 false；去背景并保存带 alpha 的 PNG |

大尺寸请求先在原生像素预算内采样，再放大到请求尺寸，结果中的 `sampling_size`、`native_resolution` 可用于区分。参考图超过模型槽位时末尾参考图会合成编号联系表，原图全部保存；蒙版占一个槽位。

图片、蒙版、透明背景所需资源会在缺失时自动补齐并校验，完整资源复用；首次调用可能较慢。图片与视频共用后端资源，建议优先使用异步接口并保留任务 ID。

### 3.2 异步生成与下载（推荐）

`POST /api/jobs` 返回 HTTP 202 和任务对象；`GET /api/jobs/{id}` 轮询。**图片终态是 `completed`／`failed`，与视频的 `done`／`error` 不同。**

```python
import time
from pathlib import Path
from urllib.parse import urljoin
import requests

QWEN = "http://192.168.0.24:7860/qwen"
API_KEY = "替换为工作台分配的API_KEY"
session = requests.Session()
session.headers["Authorization"] = f"Bearer {API_KEY}"

def checked(response):
    response.raise_for_status()
    return response.json()

job = checked(session.post(f"{QWEN}/api/jobs", json={
    "prompt": "窗边的一束向日葵，自然光，摄影作品",
    "size": "1024x1024", "steps": 20, "seed": 42, "n": 1,
}, timeout=60))
job_id = job["id"]
deadline = time.monotonic() + 7200
while time.monotonic() < deadline:
    job = checked(session.get(f"{QWEN}/api/jobs/{job_id}", timeout=30))
    if job["status"] == "completed":
        for index, image in enumerate(job["images"], 1):
            # 相对路径通常以 /qwen/ 开头，按服务根地址解析，避免重复拼接 /qwen。
            url = urljoin(QWEN + "/", image["url"])
            response = session.get(url, timeout=300)
            response.raise_for_status()
            Path(f"image-{index}.png").write_bytes(response.content)
        break
    if job["status"] == "failed":
        raise RuntimeError(job.get("error") or job.get("message"))
    print(job["status"], job.get("phase"), job.get("message"))
    time.sleep(3)
else:
    raise TimeoutError(f"客户端停止等待，服务端任务可能仍在执行：{job_id}")
```

状态：`queued`、`running`、`completed`、`failed`。返回 `total`、`completed`、`images`；`phase`、`message`、`progress` 描述阶段，采样进度可能尚不可用。成功图片带 `id`、`url`、`seed`、`steps` 等元数据。

同步／异步 API 均与工作台共用归档：执行中出现在图片创作“最近创作”，完成后进入作品管理。图片查询受 Key 归属限制。

### 3.3 同步生成与上传编辑

`POST /v1/images/generations`：JSON，字段见上表；等待完成后 HTTP 200，返回 `created`、`job_id`、`data`。`data` 每项含绝对 `url` 或 `b64_json`，并含 `sampling_size`、`native_resolution`。建议客户端至少等待 900 秒，长队列／首次下载用异步接口。客户端断开不自动删除后台任务。

```python
# 复用上一示例中的 session、QWEN、checked。
result = checked(session.post(f"{QWEN}/v1/images/generations", json={
    "model": "qwen-image-2.1", "prompt": "一只橘猫坐在窗边，温暖午后阳光",
    "size": "1024x1024", "n": 1, "steps": 20, "response_format": "url",
}, timeout=900))
print(result)
```

`POST /v1/images/edits`：multipart，至少一个 `image` 或 `image[]` 文件。多图重复字段；同时使用两种字段名时先处理全部 `image`，再处理全部 `image[]`，建议统一字段名。蒙版使用 `mask` 文件字段。

```python
# 复用上一示例中的 session、QWEN、checked。
with open("reference.png", "rb") as reference, open("mask.png", "rb") as mask:
    result = checked(session.post(f"{QWEN}/v1/images/edits",
        files=[("image", ("reference.png", reference, "image/png")),
               ("mask", ("mask.png", mask, "image/png"))],
        data={"prompt": "仅将蒙版白色区域改为花园背景", "size": "1024x1024",
              "steps": 20, "seed": 42, "n": 1, "transparent": "false"},
        timeout=900))
print(result)
```

普通参考编辑删除 `mask` 文件及其打开语句。透明图设 `transparent="true"`；开启透明背景时会在蒙版合成后处理整图的 alpha。

### 3.4 图片查询与兼容路径

下表路径相对于 Qwen 基础地址；下载、收藏和删除均需同一 Key。

| 方法与路径 | 返回／用途 |
| --- | --- |
| `GET /health` | 后端探测，含 `status`、`comfyui`、`model`、`transparent_background`；`prompt_enhancement=false` |
| `GET /v1/models` | 模型发现 |
| `POST /api/jobs` | 异步创建，HTTP 202 |
| `GET /api/jobs` | 最近任务，`jobs`、`counts.running`、`counts.queued`、`limit=100` |
| `GET /api/jobs/{id}` | 单任务及图片、进度 |
| `GET /api/images?q=猫&favorite=false&limit=100` | 图库，返回 `images`；limit 1～500，无 offset |
| `GET /api/images/{id}` | 图片元数据与参考图 URL |
| `GET /api/images/{id}/file` | 原始 PNG |
| `GET /api/images/{id}/references/{index}` | 参考图，index 从 0 起 |
| `POST /api/images/{id}/favorite` | 切换收藏状态 |
| `DELETE /api/images/{id}` | 删除图片，成功 HTTP 204，无 JSON 响应体 |

7860 根地址同时保留原生 `/v1/models`、`/v1/images/generations`、`/v1/images/edits` 和 `/api/image-studio/*`。原生异步任务是 `/api/image-studio/jobs`，原生图片是 `/api/image-studio/images`；不要把这些原生路径再拼到 `/qwen` 后面。

## 4. 作品、历史、运行状态与超分

本节路径均相对于 **7860 根地址**。

| 方法与路径 | 用途／响应约定 |
| --- | --- |
| `GET /api/config` | 当前完整分辨率列表、默认参数、加速及显存设置 |
| `GET /api/status` | 视频队列、后端状态；图片任务使用图片任务接口 |
| `GET /api/resources`、`GET /api/preflight` | 系统资源、生成前检查 |
| `POST /api/comfy/start` | 请求后台启动后端；返回后通过状态接口确认就绪，首次可能需要补齐依赖 |
| `POST /api/comfy/free` | 释放后端模型缓存；忙碌时可能 409 |
| `GET /api/jobs` | 活动视频任务，返回 `items` |
| `GET /api/job-history?offset=0&limit=100&order=desc` | 视频历史，支持 `status` 筛选；offset≥0、limit 1～100、order 为 asc／desc |
| `GET /api/works` | 最近视频作品及总数 |
| `GET /api/videos?offset=0&limit=100&order=desc` | 视频文件分页，limit 1～200 |
| `GET /api/works/page?media_type=all&offset=0&limit=100&order=desc&query=` | 作品分页；media_type 为 all／video／image，默认 video；limit 1～200；图片查询带 Key |
| `GET /api/work-thumbnail/{filename}` | 视频缩略图，JPEG |
| `GET /outputs/{filename}` | 视频文件，与任务 output 对应 |
| `GET /api/reference-input/{asset_path}` | 已归档的 H3 参考素材 |
| `DELETE /api/works/{work_id}` | 删除视频作品，成功 `{"ok":true}` |
| `DELETE /api/job-history/failed` | 清理错误／取消及缺失输出的历史记录，返回 `deleted_count`、`deleted_ids` |

分页响应通常含 `items`、`total`、`offset`、`limit`、`next_offset`、`has_more`、`order`；根据 `has_more` 和 `next_offset` 翻页。混合媒体分页中的图片仍使用各自的图片文件 API。

### 视频超分

1. `POST /api/upscale`，JSON：`{"filename":"已生成的视频.mp4"}`。只传 `/outputs/` 下的 MP4 文件名，不含路径分隔符；返回 `task_id`、`status="running"`。
2. `GET /api/upscale/{task_id}`：`running` 等待，`done` 时取 `name`、`output`，`failed` 时取 `error`。
3. 使用根地址加 `output` 下载。该超分任务表在内存中，服务重启后原 `task_id` 不再可查询。

## 5. 克隆接口入口

克隆任务独立于 H3 `/api/jobs`。以下路径均相对于 7860 根地址；复杂的演员、素材组、区域和提示词编译结构请以当前服务 `/openapi.json` 与工作台实际请求为准。部分接口请求体是通用对象，OpenAPI 不会枚举全部业务字段。

| 方法与路径 | 用途 |
| --- | --- |
| `GET /api/clone/config` | 模型可用状态与当前设置 |
| `POST /api/clone/assets` | multipart，`file` 文件与 `kind=video`／`image`；返回素材 id；视频最大 1GiB、2～7200 秒，图片最大 20MiB |
| `GET /api/clone/assets/{id}`、`GET /api/clone/assets/{id}/media` | 素材元数据与文件 |
| `GET /api/clone/assets/{id}/clip?start=0&end=3` | 指定区间裁剪视频，区间长度 2～15 秒 |
| `POST /api/clone/tasks/{kind}` | 创建任务；主要 kind：depth／analyze／generate；依赖前序素材或任务 |
| `GET /api/clone/tasks`、`GET /api/clone/tasks/{id}` | 任务列表／详情 |
| `DELETE /api/clone/tasks/{id}` | 取消任务 |
| `POST /api/clone/queue` | `{"paused":true}` 暂停后续调度，false 恢复 |
| `GET /api/clone/tasks/{id}/media` | 已完成 depth 任务的深度预览视频 |
| `GET /api/clone/tasks/{id}/source` | 已完成 depth／generate 任务的裁剪参考视频 |

最小深度提取流程：先上传视频取得 `source_id`，再发送 `POST /api/clone/tasks/depth`：

```json
{"source_id":"上传返回的素材id","start":0,"end":3,"depth_mode":"professional","depth_model":"small","remove_background":false}
```

轮询克隆任务详情，状态为 `queued`／`running`／`done`／`error`／`canceled`。`done` 后可访问 `/api/clone/tasks/{id}/media`。克隆生成的成片从任务实际返回结果获取，不把 depth 预览地址当成最终作品地址。

## 6. 错误处理与集成约定

失败响应通常为 `{"detail":"错误原因"}`；字段校验失败时 detail 可能为数组。图片兼容删除成功返回 204，不要对空响应调用 `.json()`。

| HTTP 状态 | 常见含义 |
| --- | --- |
| 400 | 视频参数、素材或业务状态无效 |
| 401 | 图片 Key 缺失、无效或已停用 |
| 403 | 外部请求访问仅限本机的密钥管理 |
| 404 | 任务／素材／文件不存在，或图片资源不属于当前 Key |
| 409 | 任务暂无可下载文件、后端忙碌、文件占用等状态冲突 |
| 410 | 视频任务记录仍在，但输出文件已丢失 |
| 413 | 部分视频参考素材上传超限；并非所有上传超限都统一返回此码 |
| 422 | 字段不完整、图片参数／蒙版等校验失败 |
| 502／503 | 生成后端、配置或依赖暂不可用；结合 detail 与任务状态处理 |

当前不提供统一生成完成 Webhook 或幂等键。重复提交会创建新任务；调用方保存 `id`，网络超时后优先查询。异步失败可能仍是 HTTP 200 的任务详情，须同时检查业务 `status`。使用各业务的终态映射，不共用同一套 done／completed 判断。

## 7. 本次核验范围

2026-10-18 按 0.4.131 源码核对参数、路由、鉴权与返回结构，并在当前服务执行只读检查：本机 `/api/config`、局域网 IP 的 `/api/node-info`、主服务和 Qwen 的 OpenAPI 均 HTTP 200；8193 无 Key 的 `/v1/models` 返回 401，8193 `/docs` 返回 404。当前主服务监听 `0.0.0.0:7860`，兼容外部入口监听 `0.0.0.0:8193`。

上述地址检查由服务电脑发起；未在另一台局域网设备上验证防火墙／网络隔离，本次文档更新未重新提交图片或视频生成任务。实际部署地址、端口、模型和可用分辨率以目标服务返回为准。
