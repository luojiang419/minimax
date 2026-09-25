# 运营与客服桌面端

独立 Tauri 2 Windows 程序。首页置顶显示待核对充值，管理员核对真实付款流水号后确认积分入账；异常任务页显示预占积分、错误原因和上游任务 ID，可凭核对依据关联上游任务或确认无消耗后释放积分；客服会话支持查看用户粘贴的故障截图并回复。程序关闭窗口时转入托盘；远程连接通过固定证书的 Rust HTTPS 通道约每 2.5 秒同步，有新申报、异常任务或客服消息时唤起窗口、请求任务栏关注。本机开发连接可用 WebSocket。

## 运行

本轮编译程序位于 `release/cloud-mode-staging-20260925/minimax-cloud-operator.exe`。登录页填写云服务地址、管理员账号名、密码；生产环境还需动态验证码。远程地址固定为 `https://115.231.35.105:8443`；当前 staging 还须填写单独的开发访问口令。开发环境可用 `http://127.0.0.1:8787`。管理员通过 `python -m cloud_service.cli create-admin --email ... --name ...` 创建，不预置默认管理员或密码。

当前环境 npm registry 连接中断，构建使用仓库已有的 Tauri CLI：

```powershell
cd cloud-operator
node ..\desktop-workbench\node_modules\@tauri-apps\cli\tauri.js build --no-bundle
```

`cargo check --offline` 与发布构建已通过。管理端会话令牌仅在本次运行内保存，退出程序后需要重新登录。没有真实收款流水时不要点击“确认到账”。
