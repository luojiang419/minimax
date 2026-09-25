# MiniMax Studio 云服务

云端账号、积分、人工核对订单、H3 任务和客服消息统一保存在服务端数据库。桌面客户端通过 HTTPS API 与 WebSocket 通信；优云主 Key 只在服务端使用。服务器使用隔离的 Docker Compose 项目，不修改本地 H3 推理服务或服务器已有容器。

## 当前功能

- 用户名＋密码＋邮箱直接注册；密码至少 4 位，Argon2id 哈希存储。登录使用用户名，邮箱只用于后续找回密码。
- 找回密码须输入用户名和登记邮箱，再通过发往该邮箱的 6 位验证码重置；验证码 10 分钟有效，旧刷新令牌作废。没有 SMTP 时仅开发模式返回测试验证码，**生产模式拒绝缺少 SMTP 配置的启动**。
- 自动登录使用可撤销刷新令牌，普通用户余额和任务积分由数据库事务处理。充值申报 `pending_review` → 管理员对照实际收款流水确认 `confirmed` → 发积分；查无款项可标记 `unpaid`，用户补付后重新提交核对。
- H3 任务先预占用户积分，由独立 Worker 向优云提交并查询。失败／取消释放积分；1080P、2K、4K 如降级到 768P，按实际档位扣费并返还差额。上游提交结果不确定时保持预占并进入人工核对，不盲目重试。
- 客服会话、文字、粘贴截图持久化在服务端，图片只通过鉴权接口读取。桌面端通过 WebSocket 增量提醒，断线后 REST 拉取。

## 本机开发

在仓库根目录安装依赖：

```powershell
.\.venv\Scripts\python.exe -m pip install -r cloud_service/requirements.txt
```

分别启动 API 和 Worker：

```powershell
.\.venv\Scripts\python.exe -m uvicorn cloud_service.asgi:app --host 127.0.0.1 --port 8787
.\.venv\Scripts\python.exe -m cloud_service.worker
```

默认开发模式使用 `data/cloud-service.sqlite3` 和**模拟上游**，不会调用优云或收款。创建管理员：

```powershell
.\.venv\Scripts\python.exe -m cloud_service.cli create-admin --email admin@example.com --name 管理员
```

正式桌面工作台默认连接 `http://127.0.0.1:8787`。部署后复制 `config/platform-cloud.json.example` 为 `config/platform-cloud.json` 并填入已通过证书验证的 `https://服务器IP:8443`。管理客服端在登录页填写同一地址。远程 HTTP 被客户端拒绝。

## 服务器部署准备

服务器目标：`/opt/minimax`，Ubuntu 22.04、Docker Compose、Nginx。`deploy/cloud-platform/compose.yml` 使用独立 PostgreSQL 数据卷，API 仅绑定服务器 `127.0.0.1:8787`，Worker 不对外开放。`deploy/cloud-platform/` 提供环境变量样例。两种正式收款码保存在私有目录，不进 Git。

生产启动要求同时配置：真实优云 API Key、管理员 TOTP 秘钥、可发送验证码的 SMTP、两种收款二维码、PostgreSQL、独立私有素材目录和 HTTPS。缺一项则 `CLOUD_ENV=production` 拒绝启动。用户已说明**目前没有 SMTP**，因此暂不能把密码找回标作可用的生产功能。

开发栈可以先在 `/opt/minimax/deploy/cloud-platform` 用 `docker compose -p minimax-cloud-staging --env-file .env up -d --build` 启动；API 只绑定服务器本机 `127.0.0.1:8787`，远程桌面客户端尚不能直接访问。正式开通前可用 `backup.sh` 同时导出 PostgreSQL 与私有素材卷，并将备份复制到服务器外；备份和恢复演练应与自动续签一起纳入上线检查。

无域名可使用 IP 证书：Let’s Encrypt 已支持 IP 短期证书，Certbot 5.4+ 可用 `--preferred-profile shortlived --webroot --ip-address <IP>` 申请；证书约 6 天有效，必须自动续签并在续签后重载 Nginx。[官方步骤](https://letsencrypt.org/2026/03/11/shorter-certs-certbot)。项目内 `deploy/cloud-platform/nginx-ip.conf.example` 仅是新服务的 8443 代理示例；服务器现有 80 端口 Nginx 正承载其他应用，证书挑战路径须谨慎追加，不能覆盖现有站点。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_cloud_service -v
.\.venv\Scripts\python.exe tests/test_cloud_platform_browser.py
```

浏览器验收覆盖注册、邮箱重置、登录、充值申报／管理员核对、客服往返、正式工作台切换云端并进入原有生成页。真实付费 H3、正式收款与 SMTP 发信尚需对应外部凭据才能验收。
