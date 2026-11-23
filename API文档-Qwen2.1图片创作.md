# 图片 API：工作流模型与 Qwen 兼容入口

自本轮改造起，OpenAI 图片接口可直接选择模型中心的全部图片工作流。`qwenimg`、`qwen21`、`krea2` 是家族别名，具体权重、LoRA、采样阶段由子工作流决定。视频模型继续走视频 API。

## 第三方应用如何选择模型

1. 配置已有的 Base URL 与 API Key，读取 `GET /v1/models?type=image`；旧端口及 `/qwen/v1/models` 同样提供目录。
2. 用 `display_name` 显示下拉选项，用 `id` 原样提交。具体组合使用 `workflow:<工作流ID>`，例如 `workflow:krea-v5`、`workflow:qwen-default`。自建工作流使用其持久 ID，不使用显示名。
3. `metadata.ready`、`supported` 和 `missing_resources` 表示资源与适配状态；未就绪模型应提示补齐，不作为可立即生成的模型。`min_request_references`、`max_request_references` 与 `reference_mode` 说明参考能力，Krea 是风格参考，不能承诺精确人物换装。
4. `metadata.parameters` 为参数 JSON Schema，客户端据此提供控件；留空的参数沿用工作流默认值。新工作流保存后刷新目录即可发现，无需修改第三方客户端的模型白名单。

请求示例（JSON 文生图，图片参考可通过 `image` 的 data URL 列表提交）：

```json
{
  "model": "workflow:krea-v5",
  "prompt": "蓝色陶瓷茶杯，米色桌面，自然光",
  "size": "768x1024",
  "steps": 8,
  "seed": 42,
  "cfg": 1,
  "sampler_name": "euler",
  "scheduler": "simple",
  "n": 1,
  "response_format": "b64_json",
  "advanced": {"secondary": {"steps": 4}, "upscale": {"steps": 2, "denoise": 0.2}}
}
```

`POST /v1/images/edits` 支持相同模型及参数，使用 `image` 或 `image[]` 上传文件；`advanced` 在 multipart 中是 JSON 字符串。也可单独传 `workflow_id`，它与带前缀的 `model` 同时出现时必须一致。OpenAI SDK 的 `extra_body` 可传扩展参数；原始 HTTP 请求顶层字段优先于嵌套 `extra_body`。

步数为1～80，多阶段工作流至少4步；种子为0～2^63−1，批量逐张加一且组合不能溢出；CFG 为0～30，降噪为0～1，`size` 宽高为64～4096、比例不超过4:1。采样器、调度器、可用阶段与该阶段字段以目录 Schema 为准，不支持的参数会在入队前拒绝。透明背景及提示词优化沿用已有链路。

显式具体工作流不会自动换成其他组合。家族别名优先使用就绪、参考图数量匹配的同族默认工作流，保留没有工作流中心配置的旧调用。任务及结果保存实际工作流、原始模型 ID、采样参数快照，调用参数不改写全局工作流设置。

标准图片调用会同步等待任务完成；耗时较长时可使用同一请求体提交 `/qwen/api/jobs`，按任务 ID 查询。模型目录与参数 Schema 是扩展元数据：第三方应用须实现读取这些字段才能自动生成参数控件；仅支持标准模型列表的应用仍可选择具体 `id` 并通过扩展参数调用。

图片 API 与工作台图片创作共用 ComfyUI、生成队列、任务库和图片归档。通过 API 提交后，无需在网页重新提交：排队及执行中的任务自动出现在图片创作的“最近创作”，成功生成的每张图片自动进入最近创作和作品管理；作品管理选择“全部”或“图片”查看。

## 地址与模型

默认本机基础地址 `http://127.0.0.1:7860`，实际端口以工作台服务状态为准。局域网调用替换为服务电脑的 IP，纯远程节点客户端使用其已配置节点地址。

**已迁移旧 Qwen Key 的应用可以保留原来的地址、端口、模型与 Key。** 当前项目接管 `127.0.0.1:8192` 本机入口与 `0.0.0.0:8193` 外部 API，原来的 `/v1/images/*`、`/api/jobs` 和 `/api/images` 路径继续有效。旧 Qwen 服务须停止以释放这两个端口；当前服务不会抢占其他进程的端口，设置页会显示实际监听状态。

新接入应用也可使用 `http://地址:7860/qwen`；使用 OpenAI SDK 时 `base_url` 为 `http://地址:7860/qwen/v1`。下表列出主端口兼容入口，原 8192／8193 仍使用表格左侧的原路径。当前实现和迁移后的资源均在本项目内，不要求旧 Qwen 项目继续运行。

| 旧客户端接口路径 | 当前兼容入口 |
| --- | --- |
| `/health`、`/v1/models` | `/qwen/health`、`/qwen/v1/models` |
| `/v1/images/generations`、`/v1/images/edits` | `/qwen/v1/images/generations`、`/qwen/v1/images/edits` |
| `/api/jobs`、`/api/jobs/{id}` | `/qwen/api/jobs`、`/qwen/api/jobs/{id}` |
| `/api/images`、`/api/images/{id}` | `/qwen/api/images`、`/qwen/api/images/{id}` |
| `/api/images/{id}/file`、`/references/{index}` | `/qwen/api/images/{id}/file`、`/qwen/api/images/{id}/references/{index}` |
| `/api/images/{id}/favorite`、删除图片 | `/qwen/api/images/{id}/favorite`、`DELETE /qwen/api/images/{id}` |

兼容任务列表包含 `jobs`、`counts.running`、`counts.queued` 和 `limit=100`，任务详情包含 `progress` 与稳定的图片 `batch_index`。图库支持 `q`、`favorite`、`limit`（1～500）；收藏使用 POST 切换状态，删除成功返回 204。接口文档为 `/qwen/docs`、`/qwen/openapi.json`。

工作台“设置 → Qwen 2.1 API Key”提供命名创建、查看／隐藏、复制密钥、复制接入信息、重置、停用及删除。旧 Key 的 ID、哈希、加密值、状态和统计保留；Key 关联的历史图片、参考图及任务也已迁移。只保存哈希的旧 Key 仍可认证，但不能还原明文；为新的调用方分配时可创建新 Key，不必重置正在使用的旧 Key。

外部图片调用必须携带 `Authorization: Bearer <API_KEY>`，Key 只能访问自己的任务、图片及参考图。管理员在本机工作台查看全部；图库 `key_id` 来源筛选仅对本机管理员有效，API 调用方始终限定为自身。账号登录与旧助手配置接口不在此次迁移范围内，`account_id` 普通账号筛选返回 422，`/qwen/health` 返回 `prompt_enhancement=false`。

- `GET /v1/models`：查询图片和视频模型。Qwen 保持原有实际权重 ID（随节点配置变化），仍为列表第一项；新增视频模型 `minimax-h3`。
- `GET /v1/models?type=image`：仅返回图片模型；`GET /v1/models?type=video`：仅返回视频模型。`/qwen/v1/models` 和旧 8192／8193 的模型列表也支持同样筛选；非法类型返回 422。
- 请求也接受别名 `qwen-image-2.1` 和 `qwen-image-2.1-uncensored`。
- `GET /api/image-studio/status`：查询模型状态。首次任务可能需要补齐模型和依赖，请预留时间。
- 本机工作台无需手动填写自身 Key；外部调用使用分配的 Key。密钥管理接口仅限本机，8193 不开放管理页和接口文档。这里的接口不是平台云端计费生图接口。

### 模型类型与调用协议

列表维持 OpenAI 格式的 `object: "list"` 和 `data`，每项保留 `id`、`object`、`owned_by`，增加 `created: 0`（未声明发布日期）、`display_name` 和类型/能力字段：

| 模型 | `type` | `metadata.protocol` | 生成入口 |
| --- | --- | --- | --- |
| Qwen Image 2.1（实际权重 ID） | `image` | `openai_images` | `POST /v1/images/generations` 或 `/v1/images/edits` |
| MiniMax H3（`minimax-h3`） | `video` | `minimax_h3` | 主服务 `POST /api/generate` 或 `/api/generate-upload` |

`metadata.input_modalities` 和 `output_modalities` 进一步区分输入输出：Qwen 输入文字/图片，输出图片；H3 输入文字/图片/视频/音频，输出视频/音频。H3 同时返回 `generation_endpoint`、`upload_endpoint`、`task_endpoint`、`download_endpoint` 及 `service: "main"`；这些路径均相对主 Web 服务，旧 Qwen 8192／8193 及 `/qwen` 路径仅用于图片兼容，视频仍连接主服务端口。

调用方可以读取每项 `type` 分组，或直接用类型筛选接口。第三方软件若忽略扩展字段，需要其适配这些字段或筛选参数才能分别显示图片和视频模型；模型发现不会自动把 H3 转换为 OpenAI 图片或聊天协议。

例如，只读取视频模型（实际地址使用工作台显示的主服务地址）：

```bash
curl "http://127.0.0.1:7860/v1/models?type=video" \
  -H "Authorization: Bearer <API_KEY>"
```

列表与筛选使用同一套 API Key 鉴权；读取列表不启动 GPU、下载模型或提交生成任务。将返回的 `minimax-h3` 用于 H3 原生接口的 `model` 字段即可，图片接口会拒绝此视频模型。

旧项目默认从同级 `qwen2.1/data/gallery.sqlite3` 只读导入一次，也可在设置页指定旧目录或数据库导入。重复导入不会覆盖当前项目之后的重置、停用或作品修改。数据位于当前 `outputs/image-studio/jobs.sqlite3`，密钥原文使用 Windows DPAPI 加密，查看时须使用原 Windows 账号；不会以明文写入配置。

| 管理操作 | 当前本机接口（旧 8192 使用 `/api/keys` 前缀） |
| --- | --- |
| 列表／创建 | `GET /api/qwen/keys`、`POST /api/qwen/keys`，创建 JSON 为 `{"name":"调用方名称"}` |
| 查看完整 Key | `GET /api/qwen/keys/{id}/secret` |
| 重置／停用 | `POST /api/qwen/keys/{id}/rotate`、`POST /api/qwen/keys/{id}/disable` |
| 删除 | `DELETE /api/qwen/keys/{id}`，保留已有图片 |
| 兼容端口与迁移状态 | `GET /api/qwen/access` |
| 指定旧数据导入 | `POST /api/qwen/import`，JSON 为 `{"path":"旧项目目录或数据库"}` |

外部调用示例（原 Key 和原地址可继续使用）：

```python
import requests

base = "http://服务电脑IP:8193"
headers = {"Authorization": "Bearer 原来分配的API_KEY"}
response = requests.get(base + "/api/jobs", headers=headers, timeout=30)
response.raise_for_status()
```

后文使用 127.0.0.1 的本机调用示例；在外部应用中同样添加上面的 `headers`。无效／停用 Key 返回 401，无权访问其他 Key 的资源返回 404。启用或迁移 Key 后，主端口的图片接口及图片作品查询也执行相同校验，不能绕过兼容入口读取其他来源的图片。

## 同步文生图

`POST /v1/images/generations`，JSON 请求；等待实际生成完成后返回 HTTP 200，客户端超时建议至少 900 秒。长队列及首次下载优先使用下文异步接口。

```python
import requests

base = "http://127.0.0.1:7860"
response = requests.post(f"{base}/v1/images/generations", json={
    "model": "qwen-image-2.1",
    "prompt": "一只橘猫坐在窗边，温暖午后阳光，自然摄影",
    "size": "1024x1024",
    "n": 1,
    "steps": 20,
    "seed": 42,
    "response_format": "url",
}, timeout=900)
response.raise_for_status()
result = response.json()
print("任务 ID：", result["job_id"])
print("图片地址：", result["data"][0]["url"])
```

响应包含 `created`、`job_id` 和 `data`。每张图片包含绝对 `url`、`sampling_size` 和 `native_resolution`。`response_format="b64_json"` 时返回 `b64_json`，不返回 `url`；**两种返回格式均保存同样的任务和图片归档，都会显示在工作台中**。

| 参数 | 说明 |
| --- | --- |
| `prompt` | 必填，非空，最长 12000 字符 |
| `model` | 可省略，使用当前安装的 Qwen Image 2.1 |
| `size` | 默认 `1024x1024`；宽高 64～4096，最大比例 4:1，支持 `auto` |
| `n` | 1～8，默认 1；每张结果分别进入作品列表 |
| `steps` | 可选，1～80；显式填写时优先于 quality |
| `quality` | 未填 steps 时：low=12、medium=20、high=40、auto=25 |
| `seed` | 可选，0～2^63-1，留空随机；批量第 N 张使用 seed+N-1，整个批次须在此范围内 |
| `response_format` | `url`（默认）或 `b64_json` |
| `image` | 可选，data URL 或 data URL 列表，最多 20 张；支持以 JSON 提交参考图编辑 |
| `transparent` | 可选，默认 false；为 true 时通过 BiRefNet 去除背景并保存带 alpha 的 PNG |
| `mask` | 可选的蒙版 data URL；必须同时提供参考图，白色区域可编辑，黑色区域保留 |

大于原生约 2K 像素预算的尺寸先以原生预算采样，再放大到请求的精确尺寸；通过返回的 `sampling_size` 和 `native_resolution` 区分。

## 上传参考图编辑

`POST /v1/images/edits`，使用 `multipart/form-data`。支持重复的 `image` 或 `image[]` 字段，最多 20 张，每张不超过 24MiB、1600 万像素。图片顺序与参考顺序一致；建议一次请求统一使用同一种图片字段名。超出模型 16 个槽位时保留前面的参考图，将末尾图片合为带编号的联系表；蒙版占用一个槽位，原始参考图全部保存。

```python
import requests

base = "http://127.0.0.1:7860"
with open("reference.png", "rb") as reference:
    response = requests.post(f"{base}/v1/images/edits",
        files=[("image", ("reference.png", reference, "image/png"))],
        data={"model": "qwen-image-2.1", "prompt": "保留主体，将背景改为雨后街道",
              "size": "1024x1024", "steps": 20, "seed": 42, "n": 1,
              "response_format": "url"}, timeout=900)
response.raise_for_status()
print(response.json())
```

编辑接口同样保存任务、原始参考图和参数，支持从作品管理重新编辑。通过 `mask` 文件上传灰度蒙版：白色编辑、黑色保留，边界做轻度羽化；无白色编辑范围时返回 422。蒙版路径使用最多约 1MP、最长边 1536 的采样预算，最后按请求的完整尺寸合成。图片创作页可以恢复透明背景设置，蒙版复用仍通过 API 提交。

透明背景设置在同步、异步、JSON 参考编辑、multipart 蒙版编辑中均可使用，也可直接在图片创作页勾选“透明背景”。BiRefNet 在 CPU 上处理，模型首次从本机已验证的缓存或固定版本下载源补齐到 `models/image-background/BiRefNet`，后续直接使用当前项目资源。需要当前 Python 环境已有 PyTorch、torchvision、transformers，并安装 `requirements-image.txt` 中的 timm；不替换现有 H3 的 PyTorch/CUDA。

旧项目使用的 BiRefNet 固定 revision 为 `e2bf8e4460fc8fa32bba5ea4d94b3233d367b0e4`，代码与权重逐文件校验 SHA-256；清单位于 `scripts/qwen21-background-model.json`，许可位于 `third_party/birefnet/LICENSE`。轻量升级包不包含模型。

```python
# 旧客户端只修改 base，仍调用原来的路径。
base = "http://127.0.0.1:7860/qwen"
with open("reference.png", "rb") as reference, open("mask.png", "rb") as mask:
    response = requests.post(base + "/v1/images/edits",
        files=[("image", reference), ("mask", mask)],
        data={"prompt": "仅修改蒙版白色区域", "size": "1024x1024",
              "steps": 20, "transparent": "true"}, timeout=900)
response.raise_for_status()
```

## 异步任务与查询

`POST /api/image-studio/jobs` 使用与文生图相同的 JSON 字段，HTTP 202 立即返回任务 `id`；参考图通过 `image` data URL 列表提交。每隔 2～5 秒查询 `GET /api/image-studio/jobs/{id}`。

```python
import time
import requests

base = "http://127.0.0.1:7860"
response = requests.post(f"{base}/api/image-studio/jobs", json={
    "prompt": "窗边的一束向日葵，自然光", "size": "1024x1024", "steps": 20,
}, timeout=30)
response.raise_for_status()
job_id = response.json()["id"]
while True:
    response = requests.get(f"{base}/api/image-studio/jobs/{job_id}", timeout=30)
    response.raise_for_status()
    job = response.json()
    if job["status"] == "failed":
        raise RuntimeError(job.get("error", "生成失败"))
    if job["status"] == "completed":
        for image in job["images"]:
            print(base + image["url"])
        break
    print(job["status"], job.get("phase"), job.get("message"))
    time.sleep(3)
```

任务状态为 `queued`、`running`、`completed`、`failed`；`phase`、`message` 及 `sample_step/sample_total` 提供实际进度。同步接口内部也使用此任务库，等待响应时即可查询并在页面看到任务。

| 查询 | 用途 |
| --- | --- |
| `GET /api/image-studio/jobs` | 最近 100 条图片任务，包含外部 API 与页面任务 |
| `GET /api/image-studio/images` | 最近 100 张图片 |
| `GET /api/image-studio/images/{id}` | 图片元数据，含 job_id、seed、steps、尺寸及提示词 |
| `GET /api/image-studio/images/{id}/file` | 原始 PNG 图片 |
| `GET /api/works/page?media_type=image&limit=200&offset=0` | 全部图片归档分页，不受最近 100 张限制 |
| `GET /api/works/page?media_type=all&limit=200&offset=0` | 视频和图片混合分页 |

作品接口支持 `query` 搜索及 `order=asc|desc` 排序，每页 1～200。为兼容旧客户端，不传 `media_type` 时仍只返回视频。图片生成失败时保留任务记录，作品列表只显示已经生成且文件存在的图片。

接口成功不依赖浏览器保持打开；关闭页面后生成仍在后台继续。外部客户端断开同步请求也不会自动删除任务或图片。
