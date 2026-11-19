# AutoDL 算力节点访问网关

## 新完整节点部署

完整自用节点使用 `full-models.json`，包括 H3 基础/多参考、Turbo、VSA、Qwen 图片及透明背景模型。优先对 AutoDL 公共模型逐文件校验后建立链接；`public_only` 权重缺失时明确提示挂载，禁止把数十 GB 权重重复下载到系统盘。公开视频版继续使用自己的精简清单。

先用标准构建入口生成当前 Linux 完整应用包。新机器还需单独安装 `runtime/supervisord.ini`、`gateway-supervisord.ini`、`cache-policy.json` 等初始托管配置、`node_monitor/` 的动态地址读取模块和 `gateway-runtime/` 锁定依赖；升级包不会覆盖这些主机配置。部署后设置 `deployment/node-env.json`、独立 Python 及 ComfyUI 目录，以完整依赖清单校验并补齐后再启动。

无卡启动时 API 仍校验完整 Linux 依赖，ComfyUI 启动器正常退出，网关和 API 继续提供工作台和集群接口。既有节点升级后需把 `minimax-comfy` 的 Supervisor 参数同步为 `startsecs=0`、`autorestart=unexpected` 和 `exitcodes=0`，并重新加载该服务配置。有卡启动继续使用现有 CUDA 探测与补齐流程。节点配置中的 GPU 调度资格及生成服务手动停止状态会保留。

### 同机多卡计算

检测到至少两张可见 NVIDIA GPU 时，托管服务按 UUID 为每卡启动一个 ComfyUI worker，最多 16 个。主卡保留原端口，其他卡使用从 18200 开始的回环端口。端口重叠时可在 `deployment/node-env.json` 中设置 `MINIMAX_GPU_WORKER_PORT_BASE`。worker 共用模型和已归档输入，各自拥有输出目录、临时目录和 ComfyUI 用户状态。

普通 H3 视频、Qwen 2.1 图片及 Openjutsu 克隆任务在空闲的可用卡之间轮转。每卡同时执行一个工作台任务。异构卡的 H3 图按可见卡中的最低显存采用分块保护。Qwen 图片使用与主卡兼容的模型和精度档位。VSA、导演、透明背景、独立扩展运行时及辅助超分继续使用主卡。显卡进程退出后可独立恢复，其余卡继续服务。已提交后端的任务按原任务记录报告结果或失败。

集群服务器页面显示各节点的空闲卡数，`GET /api/gpu-pool` 返回分卡状态。任务记录可通过 `gpu_index` 和 `gpu_name` 核对实际分配。已运行任务和原生 ComfyUI 队列参与停机与升级检查。

Linux 依赖清单的 `portable_nodes` 可引用已有校验包中的平台无关 Python 节点子集，VSA 只安装列出的源码与许可，不混用 Windows 后端或二进制。启动后端前同步应用自带输入限制、诊断和外部模型桥接；每次重启仍保留当前功能。缓存清理器支持 `check_interval_seconds`，新节点采用 21600 秒，跳过运行中任务、安装器、模型、用户素材、结果及打开的文件。

`gateway.cjs` 对应节点系统盘 `/root/minimax-node/deployment/gateway.cjs`，由现有 `gateway-supervisord.ini` 管理，接收平台应用入口并转发到本地 API 7890。公开版使用独立 `gateway-runtime` 中锁定的 `http-proxy-middleware`；旧私用镜像兼容复用原底座依赖。

必须保留 `changeOrigin:false`。浏览器的 Origin 为当前公网域名，若把 Host 改成内部 `127.0.0.1:7890`，图片创作的来源保护会拒绝正常请求。AutoDL 还可能省略 Host 的公网端口；`platform-origin.cjs` 通过上报模块读取当前实例平台地址，仅为相同域名恢复平台指定端口。每分钟重新读取，域名变化时不复用旧地址。不移除或改写 Origin、不信任请求中的任意转发域名、不写死实例地址。

`platform-origin.cjs` 必须随 `gateway.cjs` 放入节点 deployment 目录。规则回归：`node --test tests/test_compute_node_platform_origin.cjs`。

部署只替换此源码并在业务空闲时重启独立网关，无需重启 ComfyUI。制作新镜像时保存修复后的系统盘文件，启动脚本继续使用现有平台开机入口。原有 `config/gateway.json` 网络策略和私有配置保留。

`start-node.sh` 对应节点 deployment 同名文件。启动 Supervisor 后须等待 6008 网关就绪再返回外层 `improved-autostart.sh`，避免原异步启动方式与 `node server.js` 竞争相同端口。启动后台进程时关闭启动锁 FD，避免锁被 Supervisor 永久继承。系统盘内 `server.js` 已是导入同一 gateway.cjs 的兼容入口；正常启动优先由独立 Supervisor 管理网关。

### AutoDL 默认开机入口

新建或迁移实例时，不能只依赖旧镜像的外部开机命令。平台默认执行 `/etc/autodl.sh`；确认该文件不存在且节点已安装完成后，将本目录 `autodl.sh` 安装到 `/etc/autodl.sh` 并设置权限 `0755`。若已有脚本，先检查并保留其中的其他业务入口，再集成工作台启动调用，禁止直接覆盖。该脚本只转入现有 `deployment/start-node.sh`，继续执行依赖检查并由 Supervisor 托管，不绕过补齐程序。

默认入口和旧兼容入口可以指向同一启动链。验收时执行 `bash -n /etc/autodl.sh`，再运行 `bash /etc/autodl.sh`；重复执行后核对 API、ComfyUI 和网关 PID 保持不变。此检查覆盖入口执行和幂等性，不能代替整机重启测试。

公网地址须从当前实例平台环境读取，可能随新建实例变化；工作台域名对应内部 HTTP 6008，平台在公网 8443 终止 TLS，无需让应用直接监听 8443。可在节点执行：

```bash
cd /root/minimax-node
venv/bin/python -c 'from node_monitor.agent import runtime_environment,access_urls; print(access_urls(runtime_environment()))'
```

若 8443 无法访问，先检查 `/tmp/autodl.sh.log`、私有 Supervisor 状态和回环 6008/7890，再使用当前公网地址验证；不要直接沿用旧实例域名或先改防火墙。

验收必须携带真实浏览器 Origin 请求图片接口；仅用无 Origin 的 HTTP GET 无法覆盖此问题。另用网关回环入口和两个新域名/IPv6 Host 验证同源通过、跨源仍 403、桌面 Tauri 来源可用；图片生成成功后清理验收任务和文件，保持镜像无测试素材。

## Web 设置

共享 Web 页面通过 `app/browser_workbench.py` / `app/browser_settings.py` 管理当前服务器。沿用管理入口的回环连接与同源检查，由网关继续限制公网访问范围；已有助手密钥只留在服务端，空 Key 编辑保留原值，修改地址必须填写新 Key。浏览器偏好保存在各浏览器。

已有节点启用 Web 设置时，须先将当前有效 `MINIMAX_ACCELERATION_MODE`、`MINIMAX_NSFW_ENABLED`、`MINIMAX_NSFW_PROFILE` 保存到 `config/control-panel-settings.json`，再移除 `deployment/node-env.json` 中对应强制覆盖项，保留其他运行环境变量。服务端每次提交读取设置，新任务生效，进行中的任务不修改。

`deployment/gpu_runtime.py` 的 `comfy_args()` 原来写死 2GB，须应用同目录的 `web-settings-runtime.patch`，让 ComfyUI 下次启动读取显存预留；本次变更不要求立即重启 ComfyUI。制作新镜像须保存上述文件与配置迁移结果。

公开版存在 `config/public-release.json` 时自动挂载 `app/public_settings.py`。用户通过“实例设置”输入当前实例管理码，取得 8 小时 HttpOnly 会话后解锁全部服务器设置，退出或管理码轮换即失效。浏览器改用 `/api/public-settings` 管理路径，保持 `public_server` 对旧命令路径的限制；`web/public-settings.js` 必须同时进入 `public-web`，公开版 Qwen 设置继续隐藏。

## Linux 独立更新

Linux完整自用节点使用独立版本（从`0.1.0`开始），清单为`https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/linux/latest.json`。Windows仍使用原`updates/latest.json`。公开版不会自动切换为完整自用版。

自动模式每6小时检查并下载校验更新，发现新版本后弹窗显示版本及更新说明，选择“立即更新”才申请安装；选择“下次更新”或按Esc，会在当前浏览器暂缓该版本提醒6小时，刷新页面也保留，更新的版本仍会提醒。网页左上角“检查更新”可以随时重新打开已准备好的更新弹窗；手动检查也须确认安装。设置→应用偏好→Linux服务器更新可选择自动提示、手动或关闭。

用户确认后，等待视频、图片、克隆、ComfyUI队列和在途上传结束，再更新应用并重启API。依赖版本变化时才重启ComfyUI。更新成功后页面自动重连并刷新。未确认时不自动安装，旧版遗留的自动安装请求也须重新确认。

独立进程`deployment/linux_updater.py`由Supervisor托管，更新期间不依赖API存活。它校验平台、版本、大小、SHA256及全部应用文件，拒绝路径穿越和符号链接，不写`config/`、`outputs/`、模型和运行环境；保留更新前代码备份，启动失败或进程中断后恢复旧版。更新进程与GPU修复守护进程共用生成锁，阻止互相拉起旧服务。

已有节点首次引入更新器，需要先安装含更新模块的版本并在任务空闲时重启API，再执行`/root/minimax-node/venv/bin/python deployment/install_linux_updater.py`。该入口只加载新增`linux-updater`服务，不重启其他Supervisor程序。后续由网页按钮或自动模式完成更新。

发布仍使用统一入口：

```powershell
scripts/installer/build_workbench.ps1 -TargetPlatform linux -LinuxVersion 0.1.1 -OutputPath release/linux/0.1.1
scripts/installer/publish_modelscope_update.ps1 -TargetPlatform linux -OutputPath release/linux/0.1.1
```

每个Linux应用包是完整快照，包含原完整`h3-dependencies.json`、Linux完整`h3-linux-dependencies.json`、补齐程序及启动入口，禁止携带模型、Python、ComfyUI运行环境或私有数据。发布脚本先校验已有魔塔依赖、上传不可变应用版本并匿名下载验证，最后更新Linux latest。构建凭据不一致时停止发布，已发布版本不可覆盖。

Linux依赖与Windows使用独立平台快照。目前Linux基线为ComfyUI0.39.0/Python3.12，原Windows基线保持不变。依赖变化时，在已验收Linux环境用`scripts/build_h3_dependencies.py --linux --comfy-dir /root/minimax-comfy --output <新目录> --manifest scripts/h3-linux-dependencies.json --version <新依赖版本>`构建，再用`publish_h3_dependencies.ps1 -Feature linux`发布。已有依赖逐文件验证通过时不重复下载；缺失或损坏先从魔塔下载、校验及补齐，再启动生成服务。
