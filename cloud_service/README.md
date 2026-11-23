# MiniMax Studio 云服务

纯云端用户网页位于 [ai.ee2x.cn](https://ai.ee2x.cn)，目录 `/opt/minimaxvideo`，独立内部端口 `8788`。复用当前工作台完整界面，提供视频创作、素材克隆、作品管理、账号充值和个人 AI 助手；按要求不提供生图、超分及推理模型设置。与桌面共用正式云账号／积分／任务；个人助手 Key、偏好及克隆素材在网页服务器按账号隔离保存，Key 加密且不回传。部署和恢复见 [云端网页运维说明](../deploy/cloud-browser/README.md)。

云端账号、积分、人工核对订单、H3 任务和客服消息统一保存在服务端数据库。桌面客户端通过 HTTPS API 与 WebSocket 通信；优云主 Key 只在服务端使用。服务器使用隔离的 Docker Compose 项目，不修改本地 H3 推理服务或服务器已有容器。

## 当前功能

- 用户名＋密码＋邮箱直接注册；密码至少 4 位，Argon2id 哈希存储。登录使用用户名，邮箱只用于后续找回密码。
- 找回密码须输入用户名和登记邮箱提交申请；管理员通过独立渠道人工核验身份、记录依据后核发一次性 6 位验证码，10 分钟内有效，旧刷新令牌作废。系统不发送找回邮件，SMTP 可留空；仅凭用户名和邮箱不能直接重置。
- 自动登录使用可撤销刷新令牌，普通用户余额和任务积分由数据库事务处理。充值申报即 `preallocated` 并写入 `recharge_provisional` 流水，用户立即可用；管理员核实后空请求体 `POST /admin/recharge-orders/{id}/confirm` 确认为 `confirmed`，只记确认、不重复发分。无需填写付款流水号，返回 `record_no` 为自动生成的唯一内部记账编号；它不代表支付平台回执。查无实收调用 `mark-unpaid` 收回全部预分配并写 `recharge_revoke` 和审计；已使用部分形成负余额，不能继续消费，也不抵消其他用户的池内权益。补付后 `recheck` 只恢复待核对，实收确认时再恢复积分。旧 `pending_review` 订单保留原余额，只在实收确认时发分。
- 充值套餐由 `/pricing.recharge_packages` 返回并由服务端按金额分精确匹配：¥9.90→500 积分；优云文档截图六档的积分数保持不变、售价按截图价格乘 2。自定义整数金额为 ¥1–500，每元 50 平台积分；其他小数金额拒绝。生产 `CLOUD_MAX_RECHARGE_YUAN` 必须覆盖最高套餐，申报时即实时验证优云池覆盖并预分配；每账号最多一笔未核对预分配，欠额账号须联系管理员核实收款。上游不可用或额度不足时不发分。
- 算力池是平台配置的优云智算 API Key 所属账号积分：`total_points` 为有效剩余总积分（含预占），`available_points` 为当前可新建任务的积分。管理页的用户积分是平台内部账本，不代表为每个用户在优云开了独立子池。本地 mock 默认展示 10,000 模拟积分，不会查询真实 API。
- staging 可设置 `CLOUD_BALANCE_MODE=real` 单独读取真实优云积分池，同时保持 `CLOUD_UPSTREAM_MODE=mock` 以禁止真实视频提交；管理概览余额缓存 30 秒，充值预分配、历史订单实收发分与新任务创建强制读取最新余额；已预分配订单的实收确认无需再次依赖上游。生产模式要求两个模式均为 `real`。
- 用户管理：`GET /admin/users?q=&offset=0&limit=4` 查询注册普通用户及钱包，支持用户名／邮箱搜索与服务端分页；`GET /admin/users/{id}/wallet-entries` 返回最近 100 条流水，赠送流水附操作人和原因。
- 工作台充值记录通过 `GET /wallet/entries?kind=gift` 同步当前用户最近 100 条赠送到账流水，与充值订单按时间合并展示。“赠送”只显示积分、时间和到账状态，不显示付款金额或内部审计原因。类型过滤在取前 100 条之前执行，避免生成任务流水挤掉赠送消息；不传 `kind` 时保持原有全部流水接口行为。
- 手动赠送：管理员调用 `POST /admin/users/{id}/gift-points`，请求头必须带 `Idempotency-Key`，请求体为 `{"points":101,"reason":"活动奖励"}`。仅允许正常普通用户及正整数积分。复用池锁、钱包锁与原子事务，同时写 `gift` 流水和 `gift_points` 审计；同一管理员的同一请求编号重试不重复入账，改变用户、积分或原因返回 409，无需数据库结构迁移。
- 人工充值补录：管理员调用 `POST /admin/users/{id}/recharge`，携带 `Idempotency-Key`，提交 `amount_yuan`、`method` 和可选 `order_id`；`payment_reference` 可省略，系统自动生成。仅用于核实真实收款；金额按现行套餐／整数自定义金额规则兑换积分，并受单笔上限与积分池覆盖约束。自动匹配同用户、金额和付款方式的待核对／已预分配／未支付订单，无匹配时新建已确认订单，多笔匹配须明确选择；已有预分配只确认、不重复发分；传入的旧交易流水号仍全局唯一，同付款和同请求重试不重复入账。记账类型为 `recharge`，审计为 `manual_recharge`，与赠送区分。无数据库结构变化。
- 新账号管理：仅功能上线后注册的用户具有 `managed_account` 资格。管理员可通过 `POST /admin/users/{id}/credentials|reset-password|status` 主动查看账号密码、重置密码、禁用／恢复，须填写原因并记录审计；已有用户迁移后为 false，不能使用这些新增入口，原充值／赠送保持。密码用 Argon2 验证登录，新增加密副本用独立 `CLOUD_ACCOUNT_PASSWORD_KEY`（Fernet）保护；生产必须配置并加密备份该密钥，不随 JWT 密钥轮换，也不在日志／审计保存明文密码。敏感响应不缓存。
- 新旧用户视频审核：`GET /admin/users/{id}/jobs?offset=0&limit=4` 分页返回该用户全部生成任务；`POST /admin/users/{id}/jobs/{job}/playback` 校验普通用户目标和任务归属、刷新上游 HTTPS 播放地址并审计，不修改任务／计费。仅管理员可调用，旧账号无需转换资格；密码、重置及禁用仍保留原资格限制。
- 运营 Web 管理：先执行 `python scripts/sync_cloud_operator_web.py` 同步唯一前端源，Docker 构建包含 `cloud_service/operator_web`。生产启动核对资源哈希，在同源 `/admin/` 提供管理页；桌面运营端沿用固定 CA Rust 通道，浏览器使用同源 HTTPS。浏览器需信任现有私有 CA，登录需管理员密码及 TOTP，不持久保存登录令牌。
- 营收只读接口 `GET /admin/revenue?start_date=YYYY-MM-DD&end_date=YYYY-MM-DD&offset=0&limit=3&q=...` 仅限管理员、响应 no-store。收入只统计 confirmed 订单实收，以 reviewed_at（旧记录回退 created_at）归入北京时间自然日；支持最多 366 天、搜索及服务端分页。累计值不受日期筛选影响。
- 云端成本自动读取 `/query/point_packages`，独立缓存 30 秒：逐包实付分 ×（初始积分－剩余积分）/初始积分，汇总后舍入到分。预占仍含在剩余积分中，不能重复扣减；免费包零成本，待支付包排除；缺采购价时总成本/收益为未知，接口故障仍返回本地实收。积分池含同组织全部任务，不能直接当作本平台逐用户任务成本。采购现金支出与已消耗成本分别列出，无数据库迁移或财务写入。
- 赠送强制查询实时积分池，与充值共用 2 用户积分对应 1 上游积分的覆盖规则；上游故障返回 503，池不足返回 409，均不入账。`/admin/overview.allocatable_user_points` 返回 `max(0, min(上游可用×2−用户可用, 上游总额×2−用户可用−用户预占))`，每次赠送从此可分配额度扣减，实际上游余额在生成时消耗。
- H3 任务先预占用户积分，由独立 Worker 向优云提交并查询。失败／取消释放积分；1080P、2K、4K 如降级到 768P，按实际档位扣费并返还差额。上游提交结果不确定时保持预占并进入人工核对，不盲目重试。
- 任务成功后 Worker 保存优云任务 ID、实际规格、积分结算和结果 URL 等元数据，**不在平台服务器保存成片**。`GET /jobs/{id}` 只向任务所属用户返回结果；服务端会按优云任务 ID 查询最新结果 URL，桌面端直接从该 HTTPS 地址下载到用户电脑。服务端主 Key 不发送给用户。
- 客服会话、文字、粘贴截图持久化在服务端，图片只通过鉴权接口读取。桌面端通过 WebSocket 增量提醒，断线后 REST 拉取。

运营网页 `/admin/` 的 `/admin/session/login|refresh|logout` 使用专属 HttpOnly / Secure / SameSite=Strict Cookie，仅接受精确同源 POST；与桌面及其他浏览器会话独立。反向代理必须以 `$http_host` 保留端口，并把 `/admin/session/login` 纳入认证限流。前端合并并发刷新，同浏览器多标签页通过 Web Locks 串行轮换，避免互踢。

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

旧数据库升级前先做数据库、私有素材和配置备份，然后执行 `python -m cloud_service.cli migrate`。当前结构为版本 5，增加账号管理资格、加密密码副本和会话版本，已有用户默认不启用新管理，密码／状态／邮箱保持原值；旧 JWT 无版本时按 0 兼容。版本 4 的人工审核找回申请状态列保持。旧库的 `archive_ref` 列保留，新库不创建。API 和 Worker 启动以 PostgreSQL 事务级 advisory lock 防止并发迁移。不要用仅支持 v4 的旧程序启动 v5 数据库；回退须保留 v5 兼容模块，或在确认后使用升级前完整备份恢复。私有素材卷不保存生成成片。

正式桌面工作台默认连接固定证书验证的生产 HTTPS 地址；`config/platform-cloud.json` 可显式配置本机开发地址 `http://127.0.0.1:8787`。运营客服端填写同一生产 HTTPS 地址。远程 HTTP 被客户端拒绝。

本机 API 启动后，可直接打开 `http://127.0.0.1:8787/admin/`，无需额外静态服务或跨域设置。生产 Web 管理位于固定 HTTPS 地址的 `/admin/`，与 API 同源；只公开前端构建资源，不公开仓库根目录和私有配置。

需要一键启动隔离的本地演示时，在仓库根目录运行 `.\.venv\Scripts\python.exe scripts/cloud_local_demo.py`。该脚本同时运行 8787 API、8090 管理网页和 mock Worker，只监听 `127.0.0.1`；管理页地址是 `http://127.0.0.1:8090/`，静态服务只公开管理端前端目录。演示管理员账号为 `local-admin`，随机密码保存在 `.tmp/cloud-local-demo/admin-password.txt`，数据库和密钥也留在该临时目录。停止后台演示服务可运行 `powershell -NoProfile -File scripts/stop_cloud_local_demo.ps1`。此环境的积分为模拟值，不能调用真实优云生成或收款。

## 服务器部署准备

服务器目标：`/www/APP/QWEN2.1`，Ubuntu 22.04、Docker Compose、Nginx。`deploy/cloud-platform/compose.yml` 的 `CLOUD_POSTGRES_DATA` 与 `CLOUD_OBJECT_DATA` 在服务器私有 `.env` 中设置为新盘绝对路径；未设置时仍使用项目命名卷。API 仅绑定服务器 `127.0.0.1:8787`，Worker 不对外开放。两种正式收款码保存在私有目录，不进 Git。

生产启动要求同时配置：真实优云 API Key、管理员 TOTP 密钥、两张有效 PNG 收款二维码、PostgreSQL、独立私有素材目录和 HTTPS。缺一项则 `CLOUD_ENV=production` 拒绝启动。SMTP 已不作为找回密码的依赖；管理员应在核发验证码前通过独立渠道核实申请人身份，不得只凭用户名或邮箱判断。

开发栈在 `/www/APP/QWEN2.1/deploy/cloud-platform` 用 `docker compose -p minimax-cloud-staging --env-file .env up -d --build` 启动；API 只绑定服务器本机 `127.0.0.1:8787`，远程桌面客户端通过独立 Nginx 8443 和固定 CA 连接。`/opt/minimax` 现为兼容符号链接。每次服务端更新前用 `backup.sh` 同时导出 PostgreSQL 与私有素材，并将备份复制到服务器外；正式上线前仍需按生产配置做恢复演练。

公网 8443 已验证到达这台服务器，但公网 80 被转往别处、443 未到达本机。按用户选择，服务器为 8443 另建私有 CA 及 IP SAN 服务器证书；两个 Tauri 程序内置该 CA 的公开 DER，并由 Rust HTTPS 通道验证证书与目标 IP。CA 私钥仅在服务器 `/www/APP/QWEN2.1/tls/ca.key`，不进入代码仓库；必须将其加密备份到服务器之外，否则服务器丢失时需要给所有客户端更新固定信任的 CA。服务器证书可用同一 CA 续签，已通过 `minimax-cloud-cert-renew.timer` 每日检查；CA 更换仍需客户端更新。普通浏览器不会信任此证书，正式用户只能通过已固定信任的桌面程序访问。开发环境另用 Nginx 私有访问口令保护 API，正式上线配置齐全后再移除。`deploy/cloud-platform/nginx-ip.conf.example` 只监听新的 8443，不改服务器现有 80/443 站点。

远程桌面端的请求通过固定信任的 Rust 通道发送；远程客服与订单提示约每 2.5 秒通过该通道同步。服务端保留 WebSocket 给本机开发连接。任何远程明文 HTTP 都被客户端拒绝。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest tests.test_cloud_service -v
.\.venv\Scripts\python.exe tests/test_cloud_platform_browser.py
```

浏览器验收覆盖注册、管理员人工核验找回密码、登录、充值申报／管理员核对、客服往返、正式工作台切换云端并进入原有生成页。真实付费 H3 和正式收款仍需对应外部凭据才能验收。

本地完整模拟联调还会启动独立的优云协议模拟 HTTP 服务，经真实 API/Worker 请求查询积分、提交和轮询任务；工作台下载桥接读取测试 MP4，Rust 单测验证视频写到客户端且错误内容不落盘。模拟视频只放在 `tests/fixtures/`，服务端不归档生成成片。


## 2026-10-19 正式迁移状态

主用户服务已迁移到 `https://129.204.32.182:8443`，管理页 `/admin/`；目录 `/opt/minimax-cloud`。API、PostgreSQL 和唯一 Worker 在新节点运行；旧 `115.231.35.105:8443` 仅以验证 CA 的 HTTPS 代理转发，新旧入口共用新数据库。旧 API／Worker 已停止且禁用重启，旧数据库为冻结备份，不可直接重新投入写入。

新工作台 0.4.142 与运营端 0.1.4 固定新地址，保留原登录凭据；软件不检测或自动迁移旧地址配置。新机备份及证书续签保留既有 `minimax-cloud-mirror-backup.timer`、`minimax-cloud-mirror-cert.timer` 名称，但已服务正式环境；原验收写入守卫已解除。

HTTP 请求在异步入口最多同时处理 6 个，其余等待；健康检查和 WebSocket 不占该名额。上限低于数据库连接池和同步线程容量，覆盖数据库依赖的完整清理周期，避免突发轮询令线程全部阻塞在取连接上。业务幂等、事务和积分池锁保持原实现。

完整切换记录与恢复入口见 `开发任务/168-腾讯云充值管理系统镜像部署.md`。切换后回退必须同步新交易，不可恢复旧快照覆盖新数据。
