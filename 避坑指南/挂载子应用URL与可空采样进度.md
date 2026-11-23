# 挂载子应用 URL 与可空采样进度

表现：Qwen 兼容 API 挂载到 `/qwen` 后，同步生成成功但返回的下载 URL 缺少挂载前缀，访问得到 404；实际任务进入采样阶段时，兼容任务查询偶发 500。

根因：挂载子应用的 `request.base_url` 可能保留主应用根路径，仅拼接相对图片路径不能可靠保留 `/qwen`。同时，执行事件进入采样节点时采样总数和步数尚可能为 `None`，`sample_total > 0` 会抛出 TypeError。

处理：根据 `request.scope['root_path']` 生成兼容文件路径，再通过 `request.url.replace(path=..., query='')` 保留真实协议、Host 和端口。采样进度先检查总数、步数均为数值，且总数大于零；未知阶段返回 `events_available=false` 及空采样值。

验证：兼容同步生成的 URL 可以由 TestClient 和真实 HTTP 下载；增加空采样状态的详情／列表查询回归。真实页面透明任务通过兼容接口连续轮询 33 次成功，完成文件可下载。
