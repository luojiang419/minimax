# MiniMax H3 局域网 API 调用文档

适用范围：与运行 MiniMax H3 Web 服务的 Windows 电脑处于同一局域网的设备。接口依据当前 `app/server.py` 整理；实际分辨率与加速配置以运行中的 `/api/config` 为准。

## 1. 服务地址与连接

在服务电脑上运行 `scripts/start_web.ps1`。该脚本将 Web API 监听在 `0.0.0.0:7860`；`0.0.0.0` 是监听设置，**不是客户端请求地址**。`app/config.py` 的默认监听地址是 `127.0.0.1`，因此若通过其他方式启动服务，需要设置 `MINIMAX_WEB_HOST=0.0.0.0`。

在服务电脑的 PowerShell 中运行 `ipconfig`，找到当前实际连接的 Wi-Fi 或以太网适配器的 IPv4 地址。例如它是 `192.168.1.50`，局域网客户端使用：

| 用途 | 地址 |
|---|---|
| API 基础地址 | `http://192.168.1.50:7860` |
| Web 页面 | `http://192.168.1.50:7860/` |
| Swagger UI | `http://192.168.1.50:7860/docs` |
| OpenAPI | `http://192.168.1.50:7860/openapi.json` |

下文的 `192.168.1.50` 只是示例，请替换为服务电脑的实际局域网 IPv4。服务电脑自身也可使用 `http://127.0.0.1:7860`；其他设备不能使用 `127.0.0.1` 访问它。若修改了 `MINIMAX_WEB_PORT`，同时替换所有示例中的端口。

先从另一台设备访问 `/api/config`：

```powershell
$baseUrl = "http://192.168.1.50:7860"
Invoke-RestMethod "$baseUrl/api/config"
```

若连接失败，检查服务是否运行、两台设备是否在可互访的网络中，以及 Windows 防火墙是否允许服务电脑的 TCP 7860 入站。访客 Wi-Fi 的设备隔离可能阻断互访。Web API 当前没有 API Key 鉴权，请只在受信任的局域网中开放该端口。浏览器从其他站点直接调用 API 会受 CORS 限制；使用服务自带页面、同源代理或后端程序调用。

## 2. 调用流程

1. `GET /api/config` 读取可用分辨率和默认值；可调用 `GET /api/status`、`GET /api/preflight` 查看运行状态。
2. `POST /api/generate` 提交 JSON，或 `POST /api/generate-upload` 上传本地素材。成功返回 HTTP 200 和任务 `id`，任务在后台排队执行。
3. 每 3-5 秒调用 `GET /api/jobs/{job_id}`。`status` 为 `done` 时下载；为 `error` 或 `canceled` 时停止轮询。
4. `GET /api/jobs/{job_id}/download` 下载生成的视频。

## 3. 生成请求

`POST /api/generate` 使用 `Content-Type: application/json`。`POST /api/generate-upload` 使用 `multipart/form-data`，适合从客户端电脑直接上传图片或视频。

| 字段 | 必填 | 说明 |
|---|---|---|
| `prompt` | 是 | 非空提示词 |
| `mode` | 否 | `keyframes`（默认，文生视频或首尾帧）或 `references`（多参考素材） |
| `resolution` | 否 | 默认 `0.2MP 16:9 - 608x352`；必须选自 `/api/config` 的 `resolutions` |
| `duration` | 否 | 默认 2 秒，范围 1-15 秒 |
| `steps` | 否 | 默认 12，不小于 4；Turbo 模式会固定为 8 |
| `seed` | 否 | 数字种子；省略或传空字符串可随机生成 |
| `first_frame`、`last_frame` | 否 | `keyframes` 模式的首帧和尾帧图片 |
| `reference_images` | 条件必填 | `references` 模式最多 9 张图片 |
| `reference_videos` | 条件必填 | `references` 模式最多 3 个视频；与图片至少提供一种 |

纯文本生成的 PowerShell 示例：

```powershell
$baseUrl = "http://192.168.1.50:7860"
$body = @{
    mode = "keyframes"
    prompt = "A small bird flies over a quiet lake at sunrise. Water and wind sounds."
    resolution = "0.2MP 16:9 - 608x352"
    duration = 3
    steps = 12
} | ConvertTo-Json
$job = Invoke-RestMethod -Method Post -Uri "$baseUrl/api/generate" -ContentType "application/json" -Body $body
$job.id
```

JSON 图片可传完整 Data URL，或包含 `filename` 与 `base64` 的对象。每张图片最大 20MB。客户端电脑上的普通文件路径不会被远端服务读取；本地文件建议使用上传接口。

在 PowerShell 中通过 `curl.exe` 上传首帧（PowerShell 的 `curl` 可能是其他命令的别名）：

```powershell
curl.exe -X POST "http://192.168.1.50:7860/api/generate-upload" `
  -F "mode=keyframes" `
  -F "prompt=The camera slowly moves toward the subject. Gentle wind sounds." `
  -F "resolution=0.2MP 16:9 - 608x352" `
  -F "duration=3" `
  -F "steps=12" `
  -F "first_frame=@C:\media\first.png"
```

多参考素材将 `mode` 改为 `references`，并重复 `reference_images` / `reference_videos` 字段：

```powershell
curl.exe -X POST "http://192.168.1.50:7860/api/generate-upload" `
  -F "mode=references" `
  -F "prompt=<Picture 1> and <Picture 2> appear in the same scene. Ambient street sounds." `
  -F "reference_images=@C:\media\person.png" `
  -F "reference_images=@C:\media\scene.png"
```

提示词中的 `<Picture 1>`、`<Picture 2>` 按图片上传顺序引用；参考视频按 `<Video 1>` 等标签引用。参考视频大小上限 50MB，时长 2-15 秒。首尾帧请使用 `keyframes` 模式。

## 4. 查询、下载与取消

提交成功时响应含 `id`、`status`、`message`、`output`、`error` 等字段。`status` 可能为 `queued`、`running`、`done`、`error`、`canceled`。查询接口还返回队列位置和运行时间。完成时 `output` 是形如 `/outputs/xxx.mp4` 的相对 URL；推荐按任务 ID 下载。

```powershell
$baseUrl = "http://192.168.1.50:7860"
$jobId = "<提交接口返回的 id>"
$job = Invoke-RestMethod "$baseUrl/api/jobs/$jobId"
$job.status
# status 为 done 后执行：
Invoke-WebRequest "$baseUrl/api/jobs/$jobId/download" -OutFile "result.mp4"
```

`DELETE /api/jobs/{job_id}` 可以取消排队或执行中的任务。`GET /api/jobs` 返回活动任务；`GET /api/job-history?offset=0&limit=100&order=desc` 查询任务历史。任务记录持久化，但服务重启前未完成的内存任务会变为 `error`。

## 5. 其他常用接口

| 方法与路径 | 用途 |
|---|---|
| `GET /api/status` | 任务和后端状态 |
| `GET /api/resources` | GPU、内存等资源信息 |
| `GET /api/preflight` | 生成前资源检查 |
| `GET /api/works` | 最近作品元数据 |
| `GET /api/videos?offset=0&limit=100` | 全量视频分页 |
| `GET /outputs/{filename}` | 使用相对 `output` 路径访问视频 |
| `POST /api/comfy/start` | 请求启动生成后端 |
| `POST /api/comfy/free` | 释放后端模型缓存 |

失败响应通常是 `{"detail":"错误原因"}`。常见状态码：400 参数错误、404 资源不存在、409 状态冲突、410 视频文件已不存在、422 请求字段不完整、502 后端启动或通信失败。当前没有回调或幂等键，重复提交会创建不同任务。
