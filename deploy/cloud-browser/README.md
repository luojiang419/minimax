# 纯云端用户网页

正式入口：<https://ai.ee2x.cn>。用户无需安装工作台，无需填写 API Key。

页面支持注册／登录／人工核验找回密码、充值套餐及申报、客服截图、H3 文生视频／首尾帧／多参考素材、任务状态、成片播放和下载。充值仍在运营端核实实际收款后发放积分。作品列表沿用云 API 最近 100 条任务限制。

## 服务与数据

- 网页服务器：`64.90.17.151`，目录 `/opt/minimaxvideo`。
- 内部端口：`127.0.0.1:8788`，由原有 OpenResty 的独立域名站点转发；用户访问标准 HTTPS 443，无需在地址后加端口。
- `minimax-cloud-browser.service` 使用普通系统账号 `minimaxvideo`，开机启动，异常退出自动恢复。仅运行网页及同源转发，不运行生成模型、数据库副本或额外 Worker。
- 生产云 API：`https://129.204.32.182:8443`，使用现有公共 CA 校验证书，禁止关闭验证。正式 PostgreSQL、参考素材、订单、钱包、任务和客服继续存放在该主服务，沿用其备份机制。网页与桌面共用账号及积分。
- `/opt/minimax-cloud` 在网页主机上是旧的验收镜像，禁止当作用户主库启用写入或启动其 Worker。
- 前端不保存密码；记住账号只保存账号名，访问令牌限当前标签会话，刷新令牌由 HttpOnly、Secure、SameSite=Strict Cookie 保存。勾选自动登录才给 Cookie 配置 30 天有效期，退出会撤销会话。账号切换通知同域其他标签清理旧会话。
- 成片仍由原云服务返回上游 HTTPS 下载地址，网页服务器不归档生成 MP4；订单、任务及计费元数据在服务器持久保存。

```text
/opt/minimaxvideo/
  current -> releases/215-<内容哈希>/
  releases/215-<内容哈希>/cloud_service/
    __init__.py
    browser_gateway.py
    browser_web/
  shared/portal.env
  shared/ca.crt          # 仅公共 CA，未复制 CA 私钥
  shared/requirements.lock
  venv/
```

环境文件内容（无生产主 Key）：

```ini
CLOUD_PORTAL_UPSTREAM=https://129.204.32.182:8443
CLOUD_PORTAL_ORIGIN=https://ai.ee2x.cn
CLOUD_PORTAL_CA=/opt/minimaxvideo/shared/ca.crt
```

## 构建和更新

唯一界面源为 `desktop-workbench/src/cloud-mode/`，共享 `platform-api.js`、H3 载荷构建和主题动效。先执行并检查：

```powershell
.\.venv\Scripts\python.exe scripts/sync_cloud_browser.py
.\.venv\Scripts\python.exe scripts/sync_cloud_browser.py --check
.\.venv\Scripts\python.exe -m unittest tests.test_cloud_service tests.test_cloud_browser_gateway -q
node tests/test_cloud_h3.mjs
node tests/test_cloud_account_scope.mjs
```

发布只携带 `cloud_service/__init__.py`、`browser_gateway.py`、`browser_web/`，上传到新的 `releases/215-<内容哈希>/`，逐个核对哈希后切换 `current`。不上传本机配置、用户数据、模型、Windows Python 或整个工作台运行时。网关启动会核对资源清单，错误则拒绝启动。

服务器首次安装独立 Python 3 venv，按本目录 `requirements.txt` 安装；实测后运行 `venv/bin/pip freeze > shared/requirements.lock` 保存完整版本闭包，后续恢复优先用该文件。不在日常更新中升级已验证依赖。

安装本目录 systemd 单元到 `/etc/systemd/system/`；环境文件由 root 写入，组 `minimaxvideo` 只读；程序和静态资源由 root 管理，服务账号只读。启动后检查 `/healthz`，冷启动可能需要数秒，应在有上限的等待中检查。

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

页面服务可将 `current` 切回上一个已经校验的版本并重启。网页无独立用户库，回退页面不恢复、删除或覆盖正式用户数据。主服务故障时明确返回 502，不自动重发生成／充值请求；保留原页面和请求编号，在任务列表确认状态后重试。

健康检查和前端检查不代表真实付费生成已运行；本次生成、充值事务验证使用隔离的模拟环境，生产仅验证只读账号接口、收款码一致性和报价，不创建真实交易或生成任务。
