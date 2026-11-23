# AutoDL 新实例 8443 不可访问：默认开机入口缺失

2026-10-28 已在当前 GPU 节点验证。

## 表现与根因

SSH 和平台基础服务正常，工作台文件与模型仍在，但 API、ComfyUI、网关均未运行，私有 Supervisor socket 不存在。`/tmp/autodl.sh.log` 报 `bash: /etc/autodl.sh: No such file or directory`。

旧镜像的 `improved-autostart.sh` 仍存在且指向工作台，但本次实例没有通过它启动工作台。平台默认启动钩子缺失。新实例还分配了新的工作台域名，旧实例地址不能继续使用。

## 解决方法

1. 从平台 Supervisor 环境读取当前 `AutoDLService6008URL`，或调用节点 `node_monitor.agent.access_urls(runtime_environment())`。
2. 确认 `/etc/autodl.sh` 不存在后，安装仓库 `deploy/compute-node/autodl.sh` 到该路径，权限 `0755`。已有业务脚本必须保留并集成，禁止直接覆盖。
3. 执行 `bash -n /etc/autodl.sh`，再执行 `bash /etc/autodl.sh`。保留 `start-node.sh`、依赖检查和 Supervisor 启动链。
4. 检查内部 HTTP 6008 网关、7890 API、8188 ComfyUI，再从外部访问平台给出的 HTTPS 8443 地址。

8443 是平台公网 TLS 入口，工作台网关使用内部 6008。本例无需新增防火墙规则或给应用添加 8443 监听。

## 实际验证与边界

- 六项托管服务均 RUNNING；GPU 与生成后端报告就绪。
- 公网首页、节点信息、状态、生成服务控制状态及任务列表均 HTTP 200。
- 隔离 Edge 实际显示工作台及“运行正常”，页面脚本错误、资源 HTTP 错误及失败请求均为零。
- 再次执行默认入口退出 0，六个服务 PID 全部保持不变。
- 未为本次修复重启整机或提交生成任务；入口执行与幂等性已验证，整机重启后的持久化需在未来计划重启时复核。
