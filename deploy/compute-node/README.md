# AutoDL 算力节点访问网关

`gateway.cjs` 对应节点系统盘 `/root/minimax-node/deployment/gateway.cjs`，由现有 `gateway-supervisord.ini` 管理，接收平台应用入口并转发到本地 API 7890。依赖复用 `/root/zealman-app` 已安装的 `http-proxy-middleware`。

必须保留 `changeOrigin:false`。浏览器的 Origin 为当前公网域名，若把 Host 改成内部 `127.0.0.1:7890`，图片创作的来源保护会拒绝正常请求。AutoDL 还可能省略 Host 的公网端口；`platform-origin.cjs` 通过上报模块读取当前实例平台地址，仅为相同域名恢复平台指定端口。每分钟重新读取，域名变化时不复用旧地址。不移除或改写 Origin、不信任请求中的任意转发域名、不写死实例地址。

`platform-origin.cjs` 必须随 `gateway.cjs` 放入节点 deployment 目录。规则回归：`node --test tests/test_compute_node_platform_origin.cjs`。

部署只替换此源码并在业务空闲时重启独立网关，无需重启 ComfyUI。制作新镜像时保存修复后的系统盘文件，启动脚本继续使用现有平台开机入口。原有 `config/gateway.json` 网络策略和私有配置保留。

`start-node.sh` 对应节点 deployment 同名文件。启动 Supervisor 后须等待 6008 网关就绪再返回外层 `improved-autostart.sh`，避免原异步启动方式与 `node server.js` 竞争相同端口。启动后台进程时关闭启动锁 FD，避免锁被 Supervisor 永久继承。系统盘内 `server.js` 已是导入同一 gateway.cjs 的兼容入口；正常启动优先由独立 Supervisor 管理网关。

验收必须携带真实浏览器 Origin 请求图片接口；仅用无 Origin 的 HTTP GET 无法覆盖此问题。另用网关回环入口和两个新域名/IPv6 Host 验证同源通过、跨源仍 403、桌面 Tauri 来源可用；图片生成成功后清理验收任务和文件，保持镜像无测试素材。
