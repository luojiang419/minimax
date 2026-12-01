# 工作台开发者 API 文档

2026-12-01 更新。以公开 Windows 工作台 **0.4.203**、构建源码 `d6f350ae` 为基准。Linux 节点、旧版及不同部署按各自的接口能力接入。版本来源见 [魔塔公开更新索引](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json)。

## 1. 连接工作台

| 部署方式 | 基础地址 | 认证与发现 |
| --- | --- | --- |
| 本机工作台 | `http://127.0.0.1:7860` | 服务端口以启动日志或 `outputs/runtime/service-endpoints.json` 的 `web_port` 为准。访问 `/api/node-info`、`/docs`、`/openapi.json` |
| 局域网协作 | `http://<服务器IPv4>:47864` | 在工作台启用局域网服务器后，用访问码换取会话，后续发送 `X-Minimax-Lan-Session`。端口以服务端设置为准 |
| 外部图片应用 | 主服务根地址或 `/qwen` | 使用工作台签发的图片 API Key，发送 `Authorization: Bearer <key>`。主服务用 `/v1/models?type=image`，兼容服务用 `/qwen/docs` |
| 自建远程算力节点 | 管理员分配的节点地址 | 用 `/api/node-info` 检测节点能力。视频创作、克隆和图片入口按部署开放，认证沿用节点的接入配置 |
| 优云账号服务 | 部署方分配的优云 API 地址 | 使用优云访问令牌，视频任务走 `/jobs`，账户与配额归优云服务 |

`7860` 是工作台 Web 服务默认端口，ComfyUI 是下游推理服务。片场工程接口在本机回环请求或有效的局域网会话下使用。图片 Key、局域网会话和优云令牌各有自己的使用路径。需要从浏览器跨域接入时，可由应用后端代理或配置对应服务的 CORS。FastAPI 的 OpenAPI 可核对路由、查询参数和表单字段，本文补充其通用 JSON 请求体未列出的工程、镜头和生成字段。

### 局域网会话

```powershell
$env:WORKBENCH_URL = "http://192.168.1.20:47864"
$env:WORKBENCH_LAN_CODE = "<服务器访问码>"
$env:WORKBENCH_DEVICE_ID = "example-dev-renderer"
$session = Invoke-RestMethod "$env:WORKBENCH_URL/api/lan/session" -Method Post `
  -ContentType "application/json" -Body (@{
    access_code = $env:WORKBENCH_LAN_CODE
    device_id = $env:WORKBENCH_DEVICE_ID
    device_name = "Developer automation"
    user_name = "Developer"
  } | ConvertTo-Json)
$env:WORKBENCH_LAN_SESSION = $session.token
Invoke-RestMethod "$env:WORKBENCH_URL/api/ai-set/capabilities" -Headers @{
  "X-Minimax-Lan-Session" = $env:WORKBENCH_LAN_SESSION
}
```

保留固定的 `device_id`，同一设备重新连接后可继续访问该设备归属的片场工程、资产和白模。本机工作台与局域网设备分别保存工程。启用「仅使用集群算力节点」后，协作生成任务等待空闲节点，部分依赖服务器本机执行的操作返回 HTTP 409。

## 2. AI 片场创建场景与镜头

工程 API 保存完整的 `project`。工作台编辑器、下文示例复用的工程模块和渲染器均使用 `version: 1`。场景构件放在 `objects`，摄影机镜头放在 `shots`，对白放在 `script`，多场次放在 `scenes`。每个场次的 `snapshot` 是独立的工程快照。嵌套场次由编辑器校验拒绝。

| 字段或操作 | 控制方式 |
| --- | --- |
| 搭景 | `add`、`update`、`remove`。用 `kind` 选择构件，`position` 是以米计的 `[x,y,z]`，Y 向上，`rotation` 是绕 Y 轴的角度 |
| 环境 | `environment` 可设置 `hour`、`weather`、`whitebox`、`ground`、`shadows`、`fog`。开启白模会统一材质 |
| 走位与动作 | 在对象的 `motion` 中写 `path`、`speed`、`start`、`loop`、`pose`。也可用 `append-action`、`replace-action-range` 编排相对动作片段 |
| 机位 | `shot` 创建或按 ID 覆盖整个镜头，`edit-shot` 局部更新，`remove-shot` 删除。用 `start`、`duration` 定义全局区间，省略 `start` 时按顺序衔接 |
| 镜头运动 | `from`、`to` 分别给出 `position`、`target`、`fov`。用 `keys` 编排更多关键帧，其中 `time` 是镜头内的秒数。相机坐标与目标坐标应不同 |
| 多机位与跟拍 | `trackId` 区分轨道，同一轨道的区间不可重叠。用 `follow` 指向对象 ID，角色脸部跟拍可加 `followAnchor: "face"`、`followDistance` |
| 对白与生成描述 | `script` 的条目使用 `time`、`duration`、`who`、`text`，可在白模渲染时烧录字幕。每个镜头用 `prompt` 保存供图片或视频模型使用的描述 |

### 2.1 可运行示例：搭建街角、编排两镜、保存工程

准备 Node.js 22 或更新版本，并取得与服务版本匹配的工作台源码。将下列代码保存为源码根目录下的 `stage-demo.mjs` 并执行 `node stage-demo.mjs`。示例创建独立工程 ID，便于反复运行。需要导入现有工作台项目时，可在编辑器内导入脚本生成的 `stage-demo.json`。

```javascript
import { randomUUID } from "node:crypto";
import { writeFile } from "node:fs/promises";
import {
  template, transaction, sampleShot,
} from "./desktop-workbench/ai-set/core.mjs";

const base = process.env.WORKBENCH_URL || "http://127.0.0.1:7860";
const session = process.env.WORKBENCH_LAN_SESSION;
const auth = session ? { "X-Minimax-Lan-Session": session } : {};
const stage = "/api/ai-set";
const workspace = `developer-demo-${randomUUID()}`;

async function send(path, options = {}) {
  const response = await fetch(base + path, {
    ...options, headers: { ...auth, ...options.headers },
  });
  if (!response.ok) {
    throw new Error(`${response.status} ${await response.text()}`);
  }
  return response;
}
const json = (path, method, body) => send(path, {
  method, headers: { "Content-Type": "application/json" },
  body: JSON.stringify(body),
});

const view = (position, target, fov) => ({ position, target, fov });
const project = transaction(template("blank"), [
  { type: "name", value: "清晨的街角" },
  { type: "duration", value: 6 },
  { type: "environment", changes: { hour: 7.5, weather: "clear", whitebox: true } },
  { type: "add", id: "street", kind: "road", position: [0, 0, 0],
    params: { width: 8, depth: 20 } },
  { type: "add", id: "shop", kind: "shop", position: [-6, 0, 0],
    params: { width: 5, height: 4, depth: 5, floors: 1 } },
  { type: "add", id: "actor", kind: "person", position: [0, 0, -2],
    motion: { path: [[0, 0, -2], [0, 0, 3]], speed: 1, start: 0, loop: false, pose: "walk" } },
  { type: "shot", shot: {
    id: "wide", name: "街角全景", start: 0, duration: 3,
    from: view([7, 3, 5], [0, 1, -1], 48),
    to: view([6, 2.8, 4], [0, 1, 0], 48),
    prompt: "清晨空旷的旧街，横移交代街角店铺与行人的位置。",
  } },
  { type: "shot", shot: {
    id: "follow", name: "沿街跟拍", start: 3, duration: 3, follow: "actor",
    from: view([3, 1.8, 3], [0, 1.1, -2], 38),
    to: view([2, 1.6, 3], [0, 1.1, -2], 38),
    prompt: "沿街侧前方平稳跟拍，人物自然向前走，保持原有运动方向。",
  } },
]);

const path = `${stage}/workspaces/${workspace}`;
const { revision } = await (await json(path, "PUT", { project })).json();
const { id: version } = await (await json(path + "/versions", "POST", {
  name: "两镜头初稿", project,
})).json();
await writeFile("stage-demo.json", JSON.stringify(project, null, 2), "utf8");
console.log({ workspace, revision, version, shotAt4s: sampleShot(project, 4).shot.id });

if (session) {
  const render = "/api/lan/client/scene-render";
  const input = { projects: [project], width: 640, height: 360 };
  const preview = await json(render, "POST", { ...input, frame: 4, cameraId: "follow" });
  await writeFile("stage-preview.png", Buffer.from(await preview.arrayBuffer()));

  const video = await json(render, "POST", input);
  const mp4 = Buffer.from(await video.arrayBuffer());
  await writeFile("stage-preview.mp4", mp4);
  const query = new URLSearchParams({
    name: project.name, width: "640", height: "360", duration: "6",
  });
  const work = await send(`${stage}/whitebox?${query}`, {
    method: "POST", headers: { "Content-Type": "video/mp4" }, body: mp4,
  });
  console.log(await work.json());
}
```

`core.mjs` 提供与编辑器相同的 `transaction` 和 `validate`，适合调用方生成可重新编辑的工程。它属于对应版本的源码模块。工程 API 会验证版本、对象列表和体积，保存前运行完整工程校验可及早发现轨道、镜头和对象约束错误。单次事务最多 120 项操作，工程最多 600 个对象、48 个镜头，片长为 0.1–300 秒。

### 2.2 服务器渲染、程序编排与片场资产

`POST /api/lan/client/scene-render` 需要有效的局域网会话及服务器渲染运行时。源码服务可在服务端用其 Python 执行 `scripts/setup_lite_render.py`，Windows 渲染使用 Edge，Linux 使用脚本安装的 Chromium。传 `projects`、`width`、`height`。加 `frame` 时，按首个工程的指定秒数返回 PNG，可同时传 `cameraId` 锁定机位。省略 `frame` 时按工程顺序返回 MP4，可用 `burn: true` 烧录对白字幕。本机编辑器也可以导入工程并直接导出白模。

`POST /api/lan/client/scene-program` 接收 `{project, code, selectionIds?}`，在服务端运行片场 QuickJS 程序，返回 `project`、`changed`、`operations`、`checks` 和校验报告。它同样需要局域网会话和渲染运行时。例如在当前工程添加窗边长椅，传入的 `code` 可写为：

```javascript
scene.add({ id: "bench-window", kind: "bench", name: "窗边长椅", position: [1, 0, 2] });
scene.expect({ type: "position", id: "bench-window", value: [1, 0, 2] });
```

程序可以通过 `scene.mesh` 建模、`scene.shot` 创建机位、`scene.animate` 烘焙关键帧。完整指令随匹配版本的 `desktop-workbench/ai-set/program-sdk.mjs` 提供。程序接口返回结果后，可用工程保存接口写入指定工作区。

以下路径的基地址均加 `/api/ai-set`。

| 请求 | 数据与结果 |
| --- | --- |
| `GET /capabilities` | 工程版本、分享、播放控制、地图、资产、流式助手的可用标记 |
| `GET /workspaces/{workspace}` | `{project}`，尚未保存时为 `null` |
| `PUT /workspaces/{workspace}` | `{project}`，返回 `{revision}`。提交的是完整工程，更新前先读取当前版本 |
| `POST /workspaces/{workspace}/versions` | `{name, project}`，返回快照 `id`。用 `GET` 列表及 `GET /workspaces/{workspace}/versions/{id}` 回读，最多保留 40 份 |
| `POST /assets` | 原始 GLB 字节，最大 50 MiB。返回的 `url` 可写入对象 `assetUrl` |
| `GET /maps/search?q=...`、`POST /maps` | 查找地点和获取街区数据。取街区传 `{lat,lon,radius}`，半径 50–500 米，默认 200 米 |
| `POST /whitebox?name=...&width=...&height=...&duration=...` | `Content-Type: video/mp4` 并发送原始 MP4。HTTP 201 返回 `id`、`output`、`duration` 等。最大 100 MiB，时长最多 300 秒 |
| `GET /whitebox` | `offset`、`limit`、`query`、`order` 分页查找片场白模 |
| `GET /whitebox/{id}/media?download=true`、`DELETE /whitebox/{id}` | 下载或删除白模作品 |

### 2.3 分享和远程播放控制

1. `POST /api/ai-set/workspaces/{workspace}/links` 发送 `{project, role:"view", hours:24}`。返回 `id`、`url` 和 `lan_urls`。`view` 链接读取分享时的快照，`control` 链接可读取最新工程和发送播放指令。
2. 在可访问服务的网络内打开返回链接，或 `GET /ai-set/public/{token}/state` 读取工程和实时状态。浏览器直接打开分享链接时，使用服务器可达的主 Web 服务地址和返回链接的路径。专用局域网协作端口对远端请求仍检查会话。控制端可以向 `POST /ai-set/public/{token}/commands` 发送 `{"command":"seek","value":4}`。还支持 `play`、`pause`、`home`、`shot`、`view`。`seek` 的值为秒数，`shot` 的值为从 0 开始的镜头索引，`view` 的值为 `{position,target,fov}`。
3. 编辑器通过 `POST /api/ai-set/workspaces/{workspace}/live` 同步 `{time,playing,view,ack}`，并读取返回的 `commands`。自建播放端收到命令并执行后，用 `ack` 按返回的 `link` 和 `seq` 确认，例如 `{"ack":{"<link>":1}}`。
4. `GET /api/ai-set/workspaces/{workspace}/links` 查询有效分享。用 `DELETE /api/ai-set/workspaces/{workspace}/links/{id}` 撤销，过期或撤销后访问分享路径返回 410。

## 3. 用 AI 生成场景和镜头

先在工作台启用并配置 AI 助手。用 `GET /api/ai-set/assistant/providers` 发现 `providers[].id`、`chat_models`、`default_model` 及 `default_provider_ids.chat`。`POST /api/ai-set/assistant/stream` 是每一轮的规划接口。调用方读取模型产出的操作、应用并校验工程，然后按需请求下一轮。应用后的工程交由 `PUT /workspaces/{workspace}` 保存。

### 3.1 SSE 请求与事件

```json
{
  "provider": "<providers[].id>",
  "model": "<providers[].chat_models[] 中的模型>",
  "system_prompt": "你是片场导演。返回 JSON，说明场景构件、人物调度、两镜的起止时间、摄影机坐标和运镜。",
  "message": "根据 @图1 搭一条街，设计 3 秒全景和 3 秒跟拍。",
  "messages": [],
  "images": ["/api/ai-set/assistant/images/<上传返回的ID>"],
  "image_labels": ["@图1 街景参考"]
}
```

以 POST 请求读取 `text/event-stream`。忽略以冒号开头的心跳行，解析每条 `data:` 后的 JSON。`delta` 是增量文本，`done.result.text` 是完整答复，`error.detail` 是错误说明，有时附带 `status`。成功建立 SSE 连接后，助手失败可在 HTTP 200 的流内通过 `error` 返回。连接提前结束且没有 `done` 时，调用方应将这一轮视为未完成。

参考图用 `POST /api/ai-set/assistant/images` 上传 multipart，重复字段名 `files`。请求中的 `images` 使用响应 `files[].url`，与 `image_labels` 顺序一致。每轮最多 12 张，每张最多 50 MiB，支持 PNG、JPEG、WEBP、GIF，使用支持图片输入的助手模型。没有参考图时可省略 `images` 与 `image_labels`。`GET/PUT /api/ai-set/assistant/history/{workspace}` 单独保存对话记录。

### 3.2 直接复用工作台的多轮场景编排

把下面的代码追加到示例 `stage-demo.mjs` 末尾。新一轮读取工程后，可以通过自然语言指定要改的对象、镜头 ID、全局时间、轨道及镜头参数。示例保存一个可回读的 AI 版本。

```javascript
globalThis.location ??= new URL(base);
const { requestAgent, runAgent } = await import("./desktop-workbench/ai-set/agent.mjs");
const catalog = await (await send(stage + "/assistant/providers")).json();
const provider = catalog.providers.find(p => p.id === catalog.default_provider_ids.chat);
if (!provider) throw new Error("请在工作台启用并配置 AI 片场助手");

const result = await runAgent({
  project: template("blank"),
  instruction: "创建一条有路灯和小店的清晨街道。安排一个人沿街走。片长6秒，前3秒广角交代环境，后3秒跟拍人物。为两个镜头写成片提示词。",
  assistantChoices: catalog.providers.map(p => ({ id: p.id, models: p.chat_models })),
  request: (body, signal, progress) => requestAgent({
    ...body, provider: provider.id, model: provider.default_model,
  }, signal, progress, { fetcher: (url, options) => fetch(base + url, {
    ...options, headers: { ...auth, ...options.headers },
  }) }),
  onProgress: console.log,
});
if (!result.changed) throw new Error(result.summary);
const aiPath = path + "-ai";
console.log(await (await json(aiPath, "PUT", { project: result.project })).json());
await (await json(aiPath + "/versions", "POST", {
  name: "AI 场景和镜头初稿", project: result.project,
})).json();
await writeFile("stage-ai.json", JSON.stringify(result.project, null, 2), "utf8");
```

`location` 为工作台源码的浏览器服务模块提供当前地址。该 Node.js 示例启用工程读取、模板、编辑、地形、走位和自动剪辑等工具。自定义几何和程序工具可在工作台片场中运行，也可显式调用 `scene-program`。如需让助手使用上传参考图，可在 `runAgent` 参数中设置 `references: [{kind:"image", url, name, number:1}]`。

渲染 AI 生成的白模时，将第 2.1 节渲染请求的 `projects` 改为 `[result.project]`。保存白模时使用 `result.project.duration`，输出时长应与工程一致。若要逐镜生成，可用 `frame` 和对应的 `cameraId` 输出镜头参考图，再将该镜头的 `prompt` 和 `duration` 传给第 4 节的 H3 接口。

## 4. H3 视频生成与任务控制

先请求 `GET /api/config` 读取 `resolutions` 和 `defaults`，按原样提交分辨率。在本机或已接入的工作台环境，可从 `GET /api/workflows` 读取可选工作流。省略 `workflow_id` 时沿用当前工作台选择机制。

| 参数 | 用法 |
| --- | --- |
| `prompt` | 必填。每个镜头可直接使用工程里的 `shots[i].prompt` |
| `mode` | `keyframes` 支持文生、首帧、尾帧、首尾帧。多模态参考用 `references` |
| `duration`、`resolution`、`steps`、`seed` | 控制秒数、画布、采样步数与随机种子。原生生成时长 1–15 秒。实际分辨率、步数和加速方案以任务响应为准 |
| `first_frame`、`last_frame` | 用于 `keyframes` 模式。multipart 直接附图片，JSON 可传 Data URL 或 `{filename,base64}` |
| `reference_images`、`reference_videos`、`reference_audios` | `references` 模式至少一项。各最多 9 张、3 段、3 段。参考图单张最多 20 MiB，视频和音频单文件最多 50 MiB，参考视频单段 2–15 秒 |
| `reference_model` | 多参考模型，可选 `ref2va` 或 `fl2va`，具体能力取决于工作流 |
| `depth_control`、`control_video`、`control_strength` | 深度控制通过 `POST /api/generate` 的 JSON 提交。开启须使用 `references` 和 `ref2va`，同时提交普通参考素材与独立控制视频。强度 0.5–2.0 |
| `user_brief`、`prompt_plan` | 原始创作描述及规划元数据。multipart 的 `prompt_plan` 为 JSON 对象字符串 |
| `request_id` | 可传 UUID。局域网协作或集群任务可凭同一请求 ID 和原始参数核对重复提交。生成超时先查询已返回的任务 ID |

`POST /api/generate` 接受 JSON，`POST /api/generate-upload` 接受 multipart。参考媒体在提示词中按对应类型和上传顺序使用 `<Picture 1>`、`<Video 1>`、`<Audio 1>`。普通白模视频走 `reference_videos`，对结尾画面的约束可来自单独提交的 `last_frame`，两者分别属于对应模式。可先用 `POST /api/optimize-prompt` 发送 `{prompt,mode,duration,resolution}`，读取返回的 `prompt` 和 `plan`。状态接口为 `GET /api/prompt-optimizer/status`。

### 白模到 H3 成片的 Python 示例

先生成上文的 `stage-preview.mp4` 或从工作台导出一段 2–15 秒的白模，安装 `requests` 后运行。下面会创建真实视频任务。

```python
import os
import time
import uuid
from pathlib import Path

import requests

base = os.getenv("WORKBENCH_URL", "http://127.0.0.1:7860").rstrip("/")
client = requests.Session()
if token := os.getenv("WORKBENCH_LAN_SESSION"):
    client.headers["X-Minimax-Lan-Session"] = token

def checked(response):
    if not response.ok:
        raise RuntimeError(f"HTTP {response.status_code} {response.text}")
    return response

config = checked(client.get(base + "/api/config", timeout=20)).json()
payload = {
    "mode": "references", "reference_model": "ref2va",
    "prompt": "以 <Video 1> 为运镜和走位参考。还原清晨街角的两段构图，保持人物行进方向，加入写实晨光和自然街道环境声。",
    "duration": "6", "resolution": config["defaults"]["resolution"],
    "steps": str(config["defaults"]["steps"]), "seed": "42",
    "request_id": str(uuid.uuid4()),
}
with Path("stage-preview.mp4").open("rb") as source:
    response = client.post(base + "/api/generate-upload", data=payload, files={
        "reference_videos": ("stage-preview.mp4", source, "video/mp4"),
    }, timeout=120)
    job = checked(response).json()

job_path = f"/api/jobs/{job['id']}"
print(job["id"])
deadline = time.monotonic() + 7200
while time.monotonic() < deadline:
    job = checked(client.get(base + job_path, timeout=30)).json()
    print(job["status"], job.get("progress"), job.get("message"))
    if job["status"] == "done":
        with checked(client.get(base + job_path + "/download", stream=True, timeout=300)) as response:
            with Path("rendered.mp4").open("wb") as output:
                for chunk in response.iter_content(1024 * 1024):
                    output.write(chunk)
        break
    if job["status"] in {"error", "canceled", "failed"}:
        raise RuntimeError(job.get("error") or job.get("message") or job["status"])
    time.sleep(3)
else:
    raise TimeoutError(f"停止轮询，服务端任务可继续查询 {job_path}")
```

纯文本生成可用 `POST /api/generate` 发送 `mode:"keyframes"` 加公共参数。首尾帧上传使用同一 multipart 路径，以 `first_frame` 和 `last_frame` 替换 `reference_videos`。查询任务用 `GET /api/jobs/{id}`，查看历史用 `GET /api/job-history`，取消用 `DELETE /api/jobs/{id}`，下载用 `GET /api/jobs/{id}/download`。取消和删除作品是两个独立操作。长片可按镜头逐个生成，用确定的工程顺序在下游剪辑，每段分别保存对应任务 ID 与实际成片时长。

## 5. 图片生成、编辑与其他创作能力

### 5.1 图片工作流与 OpenAI 兼容调用

先用 `GET /v1/models?type=image` 读取 `data[].id`、`metadata.ready`、`metadata.parameters` 和参考图上限。工作流标识使用返回的 `workflow:<id>`，同一请求同时给出 `workflow_id` 时两者应指向同一工作流。外接客户端使用同一个 Key 查询任务与下载结果。

```powershell
$base = "http://127.0.0.1:7860"
$headers = @{ Authorization = "Bearer $env:WORKBENCH_IMAGE_KEY" }
$models = Invoke-RestMethod "$base/v1/models?type=image" -Headers $headers
$model = $models.data | Where-Object {
  $_.id -like "workflow:*" -and $_.metadata.ready
} | Select-Object -First 1
if (-not $model) { throw "请选择已准备好的图片工作流" }
$imageJob = Invoke-RestMethod "$base/qwen/api/jobs" -Method Post -Headers $headers `
  -ContentType "application/json" -Body (@{
    model = $model.id; prompt = "清晨街角，旧木招牌与暖色阳光，电影分镜静帧"
    size = "1024x1024"; seed = 42; n = 1
  } | ConvertTo-Json)
Invoke-RestMethod "$base/qwen/api/jobs/$($imageJob.id)" -Headers $headers
```

异步图片任务 HTTP 202 返回 `id`，常见状态为 `queued`、`running`、`completed`、`failed`、`canceled`。完成时取 `images[].url`，带同一 Key 下载。工作台图片页可走 `POST /api/image-studio/jobs`、`GET /api/image-studio/jobs/{id}`，对应取消操作为 `POST /api/image-studio/jobs/{id}/cancel`。

同步接口 `POST /v1/images/generations` 返回 `data[].url` 或 `data[].b64_json`，由 `response_format` 选择。图片编辑走 `POST /v1/images/edits`，multipart 中用 `image` 或重复的 `image[]` 传参考图。两个同步接口均有 `/qwen/v1` 兼容入口。采样步骤、CFG、采样器、调度器、降噪和 `advanced` 以各工作流的能力为准。更多请求示例见 [图片 API 专篇](API文档-Qwen2.1图片创作.md)。

### 5.2 外部生成供应商

在「设置 → API 配置」启用模型后，在工作台本机调用：

- `GET /api/generation-providers` 查询供应商、已配置模型及参数。模型发现和能力读取分别用 `POST /api/generation-providers/models` 和 `POST /api/generation-providers/capabilities`。
- `POST /api/generation-providers/image/jobs` 或 `POST /api/generation-providers/video/jobs` 发送 `{profile_id,model,request_id,prompt,parameters,references}`。其中 `profile_id` 来自配置列表、`request_id` 用 UUID，`parameters` 使用选中模型声明的字段，`references` 按模型协议准备，空参考传 `[]`。返回 202 后按图片或视频的原任务接口轮询。
- `POST /api/generation-providers/voice/{profile_id}/preview` 使用已配置的声音模型试听，返回 `audio` Data URL。

### 5.3 功能索引

| 能力 | 调用入口及工作方式 |
| --- | --- |
| 运行和资源检查 | `GET /api/status`、`GET /api/resources`、`GET /api/preflight`。检查队列、资源和生成准备状态 |
| 作品管理 | `GET /api/works/page?media_type=video&offset=0&limit=24`，支持 `all`、`video`、`image`、`upscaled`。白模通过片场作品接口读取。视频作品可用 `DELETE /api/works/{work_id}` 删除 |
| 视频超分 | `POST /api/upscale` 传 `{"filename":"已有原片.mp4"}`，取响应 `task_id` 或 `id`。用 `GET /api/upscale/{id}` 查询，完成后下载 `output` |
| 克隆与区间批量 | `GET /api/clone/config` 读支持项。用 `POST /api/clone/assets` 上传 multipart `kind=video` 或 `kind=image` 与 `file`，取返回的 `id`。用 `POST /api/clone/tasks/generate` 提交，`GET /api/clone/tasks/{id}` 查询，`GET /api/clone/tasks/{id}/media` 取成品。区间批量从 `/api/clone/interval-batches/capabilities` 发现 |
| Openjutsu 克隆 | `GET /api/clone/openjutsu/config`、`POST /api/clone/openjutsu/tasks`、`GET /api/clone/openjutsu/tasks/{key}`。可继续调用 `/media`、`/comparison`、`/upscale` 子路径 |
| 批量视频创作 | `GET /api/batch-tasks/capabilities` 发现版本。用 `POST /api/batch-tasks` 发送 multipart `metadata` JSON、`images` 和可选 `document`，`GET /api/batch-tasks/{id}` 查看。控制动作有 `start`、`pause`、`resume`、`stop`、`retry`，从 `/archive.zip` 下载 |
| 局部重绘与 Atlas 图层编辑 | `POST /api/image-studio/local-edits` 创建局部编辑任务。Atlas 从 `GET /api/image-studio/atlas/capabilities` 开始，可通过 `/documents`、`/references`、`/jobs/prepare`、`/jobs/{id}/run` 编排 |
| 镜头检测、转码与对比 | 已连接局域网会话时，可调用 `POST /api/lan/client/shots`、`POST /api/lan/client/transcode`，各用 multipart `file` 和 `options` JSON 字符串。前者返回镜头区间与源时间基，后者返回 MP4。对比导出走 `POST /api/lan/client/comparison` |
| 局域网队列与作品 | `GET /api/lan/queue`、`GET /api/lan/works/{id}/file`、`POST /api/lan/works/{id}/reference`。用同一个协作会话追踪任务与读取作品 |

克隆素材模式请求体示例。将 `source_id` 和 `reference_images` 中的值替换为 `/api/clone/assets` 返回的实际 ID，分辨率选自工作台配置。

```json
{
  "input_mode": "materials",
  "reference_mode": "prompt_video",
  "source_id": "<视频素材ID>",
  "start": 1,
  "end": 5,
  "reference_images": ["<图片素材ID>"],
  "prompt": "保持 <Video 1> 的镜头运动和人物节奏，参考 <Picture 1> 的场景色彩。",
  "resolution": "0.2MP 4:3 - 512x384",
  "steps": 20,
  "upscale": false
}
```

### 5.4 批量创作请求示例

把下面的 JSON 作为 multipart 字段 `metadata`，另附一份 `images` 文件。每次新建批次使用新 UUID。`images` 的文件顺序与 `assets` 对应，`items[].prompt` 来自 `document_text`，`items[].references[].assetId` 指向资产 ID。创建后批次为 `ready`，可先检查映射，再 POST 到 `/api/batch-tasks/{id}/start`。设置 `auto_start: true` 可在创建后直接开始。

```json
{
  "request_id": "aa02215b-7144-44ba-a655-b8953d4e62f5",
  "name": "街角分镜批次",
  "document_text": "镜头一：镜头平稳横移，交代清晨街角。",
  "assets": [{"id": "street", "name": "street.png"}],
  "settings": {
    "resolution": "0.2MP 16:9 - 608x352", "duration": 3, "steps": 12,
    "imageMode": "reference", "seed": 42
  },
  "items": [{
    "label": "镜头一", "prompt": "镜头平稳横移，交代清晨街角。",
    "references": [{"assetId": "street", "documentAlias": "街角参考", "purpose": "场景布局"}]
  }]
}
```

## 6. 云端账号服务与错误处理

如果部署提供优云账号 API，请带 `Authorization: Bearer <access_token>` 请求 `POST /jobs/quote`。确认返回的积分金额后，使用同一个 `{"payload":{...}}` 调用 `POST /jobs`，同时带上 `Idempotency-Key`。用 `GET /jobs/{id}` 轮询，成功状态为 `succeeded`，刷新详情以获取 `result_url`。排队阶段可用 `POST /jobs/{id}/cancel`。直接部署的远程算力节点若提供 `/api/generate`，按第 4 节调用。

下面的 JSON 可用于优云文本生成报价和提交。

```json
{
  "payload": {
    "model": "MiniMax-H3",
    "content": [{"type": "text", "text": "清晨旧街空镜，平稳横移，远处传来鸟鸣。"}],
    "resolution": "480P",
    "ratio": "16:9",
    "duration": 6
  }
}
```

优云 `duration` 为 4–30 的整数秒，`content` 必须有一条 `type: "text"`，媒体可用 `image_url`、`video_url`、`audio_url`。媒体子对象的 `url` 接受 HTTPS 或 Data URL，条目的 `role` 指定 `first_frame`、`last_frame`、`reference_image`、`reference_video` 或 `reference_audio`，须匹配媒体类型。具体计费以报价响应的 `points` 为准。

| 响应 | 客户端处理 |
| --- | --- |
| 200、201、202 | 分别按接口读取 JSON、事件流或媒体。创建任务成功后以详情接口的终态判断是否已有成品 |
| 400、422 | 核对 `detail`，修正参数、模式、素材或工程字段后重试 |
| 401、403 | 核对接口对应的凭证、会话以及本机访问要求 |
| 404、410 | 核对当前身份、任务或作品 ID、分享有效期和文件保留状态 |
| 409 | 读取冲突原因，例如暂无可下载成品、服务器启用仅集群模式、请求 ID 对应的参数发生变化 |
| 429、5xx | 查询之前的任务或工程状态，再决定是否重试。客户端等待超时后保存原有任务 ID 和请求 ID |

[局域网旧版接口参考](API文档-局域网调用.md) · [远程算力节点接口参考](API文档-云端调用.md)
