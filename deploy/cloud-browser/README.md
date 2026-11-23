# 纯云端用户网页

正式入口：<https://ai.ee2x.cn>。用户无需安装工作台，平台视频生成无需用户填写平台 Key；可在 AI 助手设置中填写自己的厂商 Key。

页面与桌面／Web 工作台使用同一份 `desktop-workbench/src/index.html` 和创作模块，支持视频创作、素材克隆、作品管理、AI 助手及账号充值。按用户要求，纯云端不提供生图、超分和推理模型设置；桌面原功能保持。充值仍在运营端核实实际收款后发放积分。作品列表沿用云 API 最近 100 条任务限制。

## 服务与数据

- 网页服务器：`64.90.17.151`，目录 `/opt/minimaxvideo`。
- 内部端口：`127.0.0.1:8788`，由原有 OpenResty 的独立域名站点转发；用户访问标准 HTTPS 443，无需在地址后加端口。
- `minimax-cloud-browser.service` 使用普通系统账号 `minimaxvideo`，开机启动，异常退出自动恢复。运行网页、个人助手、私有素材和 CPU 视频预处理，不运行生成模型、主用户库副本或额外计费 Worker。
- 生产云 API：`https://129.204.32.182:8443`，使用现有公共 CA 校验证书，禁止关闭验证。正式 PostgreSQL、生成请求、订单、钱包、任务和客服继续存放在该主服务，沿用其备份机制。网页与桌面共用账号及积分。
- `/opt/minimax-cloud` 在网页主机上是旧的验收镜像，禁止当作用户主库启用写入或启动其 Worker。
- 前端不保存密码；记住账号只保存账号名，访问令牌限当前标签会话，刷新令牌由 HttpOnly、Secure、SameSite=Strict Cookie 保存。勾选自动登录才给 Cookie 配置 30 天有效期，退出会撤销会话。账号切换通知同域其他标签清理旧会话。
- 成片仍由原云服务返回上游 HTTPS 下载地址，网页服务器不归档生成 MP4；订单、任务及计费元数据在服务器持久保存。

```text
/opt/minimaxvideo/
  current -> releases/215-<内容哈希>/
  releases/215-<内容哈希>/cloud_service/
    __init__.py
    browser_gateway.py
    browser_assistant.py browser_materials.py
    browser_web/
  shared/portal.env
  shared/ca.crt          # 仅公共 CA，未复制 CA 私钥
  shared/users/users.sqlite3
  shared/users/assistant.key
  shared/users/materials/      # 按用户 ID 哈希隔离的原始素材
  shared/requirements.lock
  venv/
```

环境文件内容（无生产主 Key）：

```ini
CLOUD_PORTAL_UPSTREAM=https://129.204.32.182:8443
CLOUD_PORTAL_ORIGIN=https://ai.ee2x.cn
CLOUD_PORTAL_CA=/opt/minimaxvideo/shared/ca.crt
CLOUD_PORTAL_STATE_DIR=/opt/minimaxvideo/shared/users
```

## 构建和更新

唯一界面源为 `desktop-workbench/src/`；`cloud-browser-bridge.js` 提供云端能力适配，`cloud-workbench.css` 仅约束云端能力，`cloud-mode/` 负责同源账号和充值。H3 编译复用 `app/prompt_optimizer.py` 及同桌面内置的四份 prompts 指南。先执行并检查：

```powershell
.\.venv\Scripts\python.exe scripts/sync_cloud_browser.py
.\.venv\Scripts\python.exe scripts/sync_cloud_browser.py --check
.\.venv\Scripts\python.exe -m unittest tests.test_cloud_service tests.test_cloud_browser_gateway -q
node tests/test_cloud_h3.mjs
node tests/test_cloud_account_scope.mjs
```

发布携带 `cloud_service/__init__.py`、三个 `browser_*.py`、`browser_web/`、`app/__init__.py`／`prompt_optimizer.py`／`clone_edit_contract.py`／`assistant_settings.py`，以及 `desktop-workbench/src-tauri/prompts/*.txt`，上传到新的 `releases/215-<内容哈希>/`，逐个核对哈希后切换 `current`。不上传本机配置、用户数据、模型、Windows Python 或整个工作台运行时。网关启动会核对资源清单，错误则拒绝启动。

服务器首次安装独立 Python 3 venv，按本目录 `requirements.txt` 安装，并安装 FFmpeg／FFprobe 以裁切和导出视频对比；实测后运行 `venv/bin/pip freeze > shared/requirements.lock` 保存完整版本闭包，后续恢复优先用该文件。不在日常更新中升级已验证依赖。

安装本目录 systemd 单元到 `/etc/systemd/system/`；环境文件由 root 写入，组 `minimaxvideo` 只读；程序和静态资源由 root 管理，服务账号只读。首次启动前创建并将 `shared/users` 的 owner 设为 `minimaxvideo`、权限设为 0700；systemd 仅放行该目录的写入。启动后检查 `/healthz`，冷启动可能需要数秒，应在有上限的等待中检查。

```bash
systemctl daemon-reload
systemctl enable --now minimax-cloud-browser
systemctl restart minimax-cloud-browser
curl -fsS http://127.0.0.1:8788/healthz
curl -fsS https://ai.ee2x.cn/api/health
```

## 域名与证书

站点配置：`/opt/1panel/www/conf.d/ai.ee2x.cn.conf`，示例见本目录。OpenResty 容器名 `1Panel-openresty-Z7GQ`，只新增此域名站点，不修改已有站点。

证书通过现有 Certbot webroot 验证签发：

- webroot：`/opt/1panel/www/sites/ai.ee2x.cn/acme`。
- 原证书：`/etc/letsencrypt/live/ai.ee2x.cn/`。
- OpenResty 挂载内的副本：`/opt/1panel/www/sites/ai.ee2x.cn/ssl/`。
- 续期：现有 `certbot.timer`；专用部署钩子 `/etc/letsencrypt/renewal-hooks/deploy/minimax-cloud-browser.sh` 在本域名续期后复制证书并校验／平滑重载 OpenResty。私钥不进入代码仓库。

正式主服务网关将网页服务器 `64.90.17.151` 与原旧入口 `115.231.35.105` 列为可信代理。网页 Nginx 覆盖 `X-Forwarded-For`，本机网关验证 IP 后转发，主服务按真实访问者限流。禁止信任任意公网代理或将 8788 暴露公网。

## 故障与回退

```bash
systemctl status minimax-cloud-browser
journalctl -u minimax-cloud-browser -n 60 --no-pager
docker exec 1Panel-openresty-Z7GQ nginx -t
```

页面服务可将 `current` 切回上一个已经校验的版本并重启。网页的助手／素材状态保存在独立持久目录；回退页面不恢复、删除或覆盖该目录，也不覆盖正式 PostgreSQL 用户数据。主服务故障时明确返回 502，不自动重发生成／充值请求；保留原页面和请求编号，在任务列表确认状态后重试。

健康检查和前端检查不代表真实付费生成已运行；本次生成、充值事务验证使用隔离的模拟环境，生产仅验证只读账号接口、收款码一致性和报价，不创建真实交易或生成任务。


## 个人 AI 助手与持久数据

- `/portal/bootstrap` 和 `/portal/command/{name}` 每次通过正式云 `/me` 核验访问令牌，服务端确定用户 ID，拒绝客户端指定其他用户。
- 助手 URL、模型、开关和 API Key 按用户隔离；Key 使用 `shared/users/assistant.key` 加密后入 SQLite，响应只给 `hasKey`，不会给明文或密文。保存时 Key 留空可保留原值；修改 URL 必须重新填写 Key。
- **备份必须同时保留 `users.sqlite3`、`assistant.key` 和 materials。** 活跃 SQLite 使用 backup API，不能只复制主文件而漏 WAL；Key 丢失后无法恢复已有助手 Key。该数据目录不随应用发布覆盖。主服务原有数据库备份不包含此新增目录。
- 同源 POST 校验 Origin，Cookie 仅用于登录刷新，业务使用 Bearer 令牌；账号切换清除旧 UI 状态，准备队列按账号使用各自的 IndexedDB 和锁。上传素材的接口在 multipart 落盘前先核验身份。
- 助手只连接官方 HTTPS 域名，禁止内网、带认证／查询参数的 URL、非标准端口和重定向，避免充当任意代理。桌面端仍可配置自己的本机兼容 API。
- 素材单图上限 128 MiB、原始视频 384 MiB；每用户素材上限 2 GiB、总上限 8 GiB，磁盘低于 1 GiB 时拒绝上传。正式 H3 请求仍受现行 72 MiB 及单段 50 MiB 限制。
- 选区以单路 CPU FFmpeg 输出 MP4，不运行深度模型；对比导出只接受当前账号的素材 ID 和成功任务 ID，从正式接口获取结果地址，不接收任意下载 URL。临时视频在响应完成后删除。
- 同源 API 与个人助手的操作都不自动重发付费 POST。视频生成仍复用主平台幂等键和计费事务，个人助手费用由用户的厂商 Key 承担。

## 厂商官方资料核对（2026-10-24）

| 厂商 | 预置 URL | 模型选择 |
| --- | --- | --- |
| DeepSeek | `https://api.deepseek.com/v1` | 从实际返回列表优选 `deepseek-flash`，再选其他 Flash；保留用户显式选择 |
| Moonshot / Kimi | `https://api.moonshot.cn/v1` | 优先列表中的 `kimi-k3.1-pro`，没有时使用实际可用模型 |
| MiniMax 国内 | `https://api.minimax.cn/v1` | 优先列表中的 `MiniMax-M3.1-Flash` |
| MiniMax 国际 | `https://api.minimax.io/v1` | 使用账号实际可用的模型列表 |
| 通义千问 | `https://dashscope.aliyuncs.com/compatible-mode/v1` | 自动获取当前 Key 可用模型，优先预设聊天模型 |
| SiliconFlow | `https://api.siliconflow.cn/v1` | 同上 |
| 智谱 GLM | `https://open.bigmodel.cn/api/paas/v4` | 同上 |
| Groq | `https://api.groq.com/openai/v1` | 同上 |
| Gemini | `https://generativelanguage.googleapis.com/v1beta/openai` | 同上 |
| OpenRouter | `https://openrouter.ai/api/v1` | 同上 |

来源：[DeepSeek 最新 Flash](https://api-docs.deepseek.com/quick_start/pricing/)、[DeepSeek 模型列表](https://api-docs.deepseek.com/api/list-models/)、[Kimi 快速开始](https://platform.kimi.com/docs/get-api-key)、[MiniMax OpenAI 兼容接口](https://platform.minimax.cn/docs/api-reference/text-openai-api)、[阿里云地址与地域](https://help.aliyun.com/en/model-studio/base-url)、[SiliconFlow](https://docs.siliconflow.cn/docs/userguide/quickstart)、[智谱](https://docs.bigmodel.cn/cn/guide/develop/http/introduction)、[Groq](https://console.groq.com/docs/api-reference)、[Gemini](https://ai.google.dev/gemini-api/docs/openai)、[OpenRouter](https://openrouter.ai/docs/quickstart)。

输入 Key 后自动查询模型，保存和后续调用使用真实返回的 ID，不将静态预设假装成查询结果。验证使用隔离模拟厂商接口，未使用真实用户 Key 触发付费助手调用。
