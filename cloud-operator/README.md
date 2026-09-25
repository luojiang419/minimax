# 运营与客服桌面端

独立 Tauri 2 Windows 程序。首页置顶显示待核对充值，管理员核对真实付款流水号后确认积分入账；客服会话支持查看用户粘贴的故障截图并回复。程序关闭窗口时转入托盘；有新的充值申报或客服消息时，通过 WebSocket 同步并唤起窗口、请求任务栏关注，另有 15 秒轮询补偿。

## 运行

已编译程序位于 `release/cloud-operator-0.1.0/minimax-cloud-operator.exe`。登录页填写云服务地址、管理员账号名、密码；生产环境还需动态验证码。远程地址必须为有效 HTTPS，例如 `https://服务器IP:8443`。开发环境可用 `http://127.0.0.1:8787`。管理员通过 `python -m cloud_service.cli create-admin --email ... --name ...` 创建，不预置默认管理员或密码。

当前环境 npm registry 连接中断，构建使用仓库已有的 Tauri CLI：

```powershell
cd cloud-operator
node ..\desktop-workbench\node_modules\@tauri-apps\cli\tauri.js build --no-bundle
```

`cargo check --offline` 与发布构建已通过。管理端会话令牌仅在本次运行内保存，退出程序后需要重新登录。没有真实收款流水时不要点击“确认到账”。
