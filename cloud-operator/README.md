# 运营与客服桌面端

独立 Tauri 2 Windows 程序。首页置顶显示待核对充值，管理员核对真实付款流水号后确认积分入账；异常任务页显示预占积分、错误原因和上游任务 ID，可凭核对依据关联上游任务或确认无消耗后释放积分；客服会话支持查看用户粘贴的故障截图并回复。关闭窗口可选隐藏到托盘、最小化到任务栏或退出。远程连接通过固定证书的 Rust HTTPS 通道约每 2.5 秒同步，有新申报、异常任务或客服消息时唤起窗口、请求任务栏关注。本机开发连接可用 WebSocket。

此程序只负责运营、充值核对、异常任务、密码找回、客服与积分池。视频生成工作台和克隆中心属于独立的用户端 `MiniMax H3 工作台`（`desktop-workbench/`），不包含在运营客服端安装包中。运营端界面固定在单页窗口，记录较多时通过页码切换。

## 运行

安装包位于 `release/cloud-operator-setup/MiniMax-Studio-Cloud-Operator-Setup-0.1.1.exe`。登录页填写云服务地址、管理员账号名、密码和动态验证码。勾选“记住并自动登录”后，刷新令牌由 Windows DPAPI 加密保存在当前用户目录，下次启动会自动恢复；登出会撤销令牌并删除本地会话。远程地址固定为 `https://115.231.35.105:8443`，公网入口不再要求开发访问口令。开发环境可用 `http://127.0.0.1:8787`。管理员通过 `python -m cloud_service.cli create-admin --email ... --name ...` 创建，不预置默认管理员或密码。

在仓库根目录构建 Windows 程序和 Inno Setup 安装包：

```powershell
cargo build --release --manifest-path cloud-operator/src-tauri/Cargo.toml
ISCC.exe scripts\installer\cloud-operator.iss
```

没有真实收款流水时不要点击“确认到账”。
