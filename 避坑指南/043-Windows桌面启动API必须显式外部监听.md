# Windows 桌面启动 API 必须显式外部监听

## 表现

- 桌面工作台可以正常调用 `http://127.0.0.1:7860`，其他电脑和公网端口映射用户却无法连接。
- API 路由和 Swagger 仍存在，看起来像是外部 API 功能被删除。

## 根因

`app.config.WEB_HOST` 的安全默认值是 `127.0.0.1`。云端启动脚本会显式设置 `MINIMAX_WEB_HOST=0.0.0.0`，但早期 Windows 桌面启动器只执行 `python -m app.server`，导致自动启动的服务回落到回环地址。此时本机健康检查仍通过，无法暴露问题。

## 解决方法

- `desktop-workbench` 和 `control-panel` 启动 Python 子进程时显式设置 `MINIMAX_WEB_HOST=0.0.0.0`。
- `scripts/start_web.ps1` 使用相同设置，避免手工启动再次退回本机监听。
- 桌面前端和健康检查仍使用 `127.0.0.1:7860`，外部调用使用局域网地址或公网映射地址。

## 验证

```powershell
Get-NetTCPConnection -LocalPort 7860 -State Listen
Invoke-RestMethod http://<局域网IP>:7860/api/config
Invoke-RestMethod http://<公网映射地址>/openapi.json
```

监听地址必须是 `0.0.0.0`，不能只验证 `127.0.0.1` 返回成功。公网验证还应确认 `/api/generate`、`/api/generate-upload`、任务查询、历史、下载和作品接口仍在 OpenAPI 中。
