# Qwen Image 2.1 图片 API

图片 API 与工作台图片创作共用 ComfyUI、生成队列、任务库和图片归档。通过 API 提交后，无需在网页重新提交：排队及执行中的任务自动出现在图片创作的“最近创作”，成功生成的每张图片自动进入最近创作和作品管理；作品管理选择“全部”或“图片”查看。

## 地址与模型

默认本机基础地址 `http://127.0.0.1:7860`，实际端口以工作台服务状态为准。局域网调用替换为服务电脑的 IP，纯远程节点客户端使用其已配置节点地址。

**替代旧 `G:\app\qwen2.1` 客户端时，将基础地址改为 `http://127.0.0.1:7860/qwen`。** 兼容入口保留旧生图 API 的路径和返回结构；下面的基础原生接口与它共用任务库，任务、图片无需搬运。当前接口实现、模型及透明背景资源均在本项目内，不要求旧 Qwen 项目继续存在。

| 旧客户端接口路径 | 当前兼容入口 |
| --- | --- |
| `/health`、`/v1/models` | `/qwen/health`、`/qwen/v1/models` |
| `/v1/images/generations`、`/v1/images/edits` | `/qwen/v1/images/generations`、`/qwen/v1/images/edits` |
| `/api/jobs`、`/api/jobs/{id}` | `/qwen/api/jobs`、`/qwen/api/jobs/{id}` |
| `/api/images`、`/api/images/{id}` | `/qwen/api/images`、`/qwen/api/images/{id}` |
| `/api/images/{id}/file`、`/references/{index}` | `/qwen/api/images/{id}/file`、`/qwen/api/images/{id}/references/{index}` |
| `/api/images/{id}/favorite`、删除图片 | `/qwen/api/images/{id}/favorite`、`DELETE /qwen/api/images/{id}` |

兼容任务列表包含 `jobs`、`counts.running`、`counts.queued` 和 `limit=100`，任务详情包含 `progress` 与稳定的图片 `batch_index`。图库支持 `q`、`favorite`、`limit`（1～500）；收藏使用 POST 切换状态，删除成功返回 204。接口文档为 `/qwen/docs`、`/qwen/openapi.json`。

本轮按用户选定范围迁移生图能力，不迁移旧账号、API Key 管理或旧图库数据。兼容入口沿用当前工作台服务的权限边界，不把旧 Bearer Key 当作账号隔离凭据；旧 `account_id/key_id` 来源筛选明确返回 422。原项目的助手配置接口不在本轮范围内，`/qwen/health` 如实返回 `prompt_enhancement=false`。

- `GET /v1/models`：查询实际模型 ID，当前为 `qwen-image-2.1-UC-Q6_K.gguf`。
- 请求也接受别名 `qwen-image-2.1` 和 `qwen-image-2.1-uncensored`。
- `GET /api/image-studio/status`：查询模型状态。首次任务可能需要补齐模型和依赖，请预留时间。
- 本机图片 API 沿用现有 Web 服务的连接和鉴权配置；本地服务无需 API Key。这里的接口不是平台云端计费生图接口。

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
