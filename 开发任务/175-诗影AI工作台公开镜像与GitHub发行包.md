[CODEX_LONG_TASK_CONTINUE_V3]

# 诗影 AI 工作台公开镜像与 GitHub 发行包

状态：用户最新明确“先不上传了，把问题修复好就可以”，本轮停止系统镜像保存、共享导入和AutoDL上架，不再要求切换账号。公开版稳定服务正常，已移除生成维护限制；GitHub此前已PUBLIC，main64817a5。
下一步：本轮现有修复已部署验收；178新增前端需求由“恢复云服务器设置页”聊天继续完成验收、有限静态部署和交付，无需等待镜像冻结。保持API/Comfy运行，不做保存镜像前的停机/管理码清理。
TODO：175无剩余修复操作；178继续其独立需求。平台镜像/上架按用户要求暂缓，后续明确恢复发布时再保存新镜像。
最近验证：公版 ready=true、assistantConfigured=false、队列空；4 秒 608×352/8 步真实 Ref2VA 克隆完成，96 帧可解码，实际 assistant/deepseek-flash。完整设置在真公网 owner 解锁、保存/刷新/退出及6分类均通过；新增 owner/脱敏/保留其他助手等单测9 passed，Ruff通过。最新上传资源9b0157b已由授权聊天有限同步。
Branch/Commit：feat/node-monitor-and-clone-parity；公版模块770e174，177基线7a4cb92。GitHub luojiang419/shiying-ai-workbench 已PUBLIC，main64817a5，已推送；待178最终更新，不将临时源码包当正式镜像。主仓库未重复push。
阻塞：修复本身无账号阻塞。平台发布已由用户取消，不再等待登录；实际新系统镜像未保存/上传，未提交审核。当前ready=true、无任务、个人助手Key为空（公开版转换后的预期状态），生成维护503已解除；使用者需在/setup/配置自己的Key。

## 范围与授权

- 最初用户选择副本制作；副本 SSH 握手失败且监控离线，用户确认已释放副本。随后明确选择“原服务转公开版，先备份私有配置”，本轮据此更新目标；原服务 792227de86cc 可清理个人 Key、监控凭据和配置备份，先在本地保存加密恢复包。不再尝试副本 SSH。
- GitHub 托管源码/部署说明，不上传模型、Python/ComfyUI 运行环境、完整镜像、DOC、配置备份、任务数据或个人凭据。公开版默认用户首次配置自己的 DeepSeek Flash Key。
- 盈利版不包含 Qwen-Image 2.1 权重/功能；其他模型和依赖保留许可/来源，未确认授权项不包装成自有模型或原创算法论文。
- 优先复用已验证 Linux 算力节点后端、174 动态域名/端口校验、自启及依赖检查；不盲目覆盖 Linux 适配或重建大型运行环境。
- 复制实例脱敏必须覆盖私有配置备份/rollback、历史数据和个人令牌；Key 密文及主密钥同时留在镜像也算可恢复凭据，不能作为脱敏。

## 已完成与恢复信息

- 用户明确同意原服务公开转换。已流式备份到 **G:/app/minimax-private-backups/shiying-full-20261018-170823/**：private-source.tar.gz.fernet（原配置/代码/启动入口/客户端凭据）、completed-user-media.tar.gz.fernet（原6f63结果）、user-media-0a760ccc-c544-4ec9-82c7-de06d6abf12f.tar.gz.fernet（第二个真实用户任务）、unused-base-application.tar.gz.fernet（未使用底座应用代码/配置）。backup-key.dpapi 绑定当前Windows账号；已实际解密验证，备份从未放入Git或云镜像。
- 原6f63 15秒50步任务和后续0a760 10秒50步任务全部保留至done，分别备份媒体后才清理。未取消或中断用户任务。维护标记 /root/minimax-node/config/public-maintenance.json 只阻止公网POST新增生成，现有任务/GET/素材上传不受影响；最终停机保存前移除此标记。
- 云端 /root/minimax-node 采用 app.public_server 独立入口，静态为 public-web；按公开标记不初始化image_studio，也不绑定旧图片端口。公开模型清单只含5个H3核心资产及RealESRGAN。Qwen-Image2.1、8B图片编码器、非商业VDA Base及图片背景模型已移除本机别名/副本，不改只读公共库。
- 私有助手配置、主密钥、监控凭据、rollback、测试媒体、shell凭据等已清理，已知旧凭据扫描0。私人 reporter 已shutdown，/etc/autodl.sh 上报块移除；公开版不回传客户节点信息，原腾讯云监控将显示离线（预期）。
- 原底座 /root/zealman-app 非依赖内容先加密备份，再清理55项旧代码/配置/数据；仅保留自己的兼容启动脚本/JS入口。网关改用 /root/minimax-node/gateway-runtime 内 http-proxy-middleware@3.0.5（19依赖，npm官方安装，ignore-scripts），不再依赖原底座应用代码。
- 完整设置由用户在“恢复云服务器设置页”聊天授权同步统一部署，确认人类答复“允许同步并统一部署”。后续消息/协调授权持续；对应线程01a14e30-8861-7b83-b355-a85a83a4b090。对方176已做9项线上API+真实浏览器6分类设置保存回读，177已提交9b0157b并有限同步static，不重启API/Comfy、不写Key；最后仅上传唯一名自制素材并精确清理。
- 公版node-env已去除加速/NSFW/VRAM环境固定覆盖，控制值保存在panel文件std/8/false/VRAM2；Comfy参数读配置。首次模板漏MINIMAX_COMFY_PYTHON导致Comfy FATAL，已补/root/miniconda3/bin/python及MANAGED_NODE=1，服务ready恢复并实际生成通过。native-repair.txt已随运行源码收录，最终包须含requirements-image.txt，Node cryptography约束与native49兼容。
- 快捷Flash配置由管理码保护，Key验证成功才Fernet落盘，重新启动API后确认可用；公开owner码依当前AutoDL UUID换发，8小时Cookie会话保护完整设置。快捷入口后来补充保留其他助手/动态显示默认模型，相关单测通过；这些新后台文件已更新云端并重启API，当前无Key。
- 唯一GPU公版验收：7a4a9b1da17b487bad646e7be5b28cb9，自制蓝球视频/橙立方体图，4秒608×352、8步、seed17520261018，不含用户素材。真实Flash、实际Ref2VA、96帧可解码；随后API暂停、公开脱敏脚本再清理一次、清Comfy历史、重启API。结果仅本地 outputs/public-release/live-check/，不进入发行包。
- 本地源码发行包v1-v7均是暂存候选，最新v7约1.08MB，**不是实际AutoDL镜像**。builder当前基于9b0157b，先保留 .tmp/node175-runtime 的Linux app适配，再显式覆盖新settings3模块；HTML仅注入一次public-release.js；末尾按LF规范化后重算Web清单，剔除未发image-studio项。快照和完整H3依赖清单持续保留。
- 云端最终需要补丁/包一致性校验，主代码不能用旧cf67219覆盖新设置；最终GitHub包应补最新gateway依赖锁/独立启动、public_smoke_check.py、描述模型/保留其他provider修复和Base深度下载禁止。
- 工具：.tmp/node170-connections.py（原SSH与Tencent）、.tmp/update-node175-final-backend.py、.tmp/cleanup-node175-live-check.py、.tmp/verify-node175-live-clone.py、.tmp/backup-node175-stream.py。敏感值只在内存，严禁打印或提交DOC/SSH副本。

## 2026-10-18 最终冻结前准备

- 177 代码最终基线7a4cb92，文档007a542。178追加视频耗时/上传中提交快照/浏览器裁切，已通知等待其验收，暂不保存镜像。
- 当前候选 release/shiying-ai-workbench-0.4.138-public.zip：1,084,966字节、213项receipt，SHA256 b1d59380deb284a353c830fbec7aa7e024588db8bfa4dbca84cbcc6ac353acf5。receipt全部匹配、Web34项清单全部匹配、已知个人DeepSeek明文匹配0。该包待178集成后替换，不能视为实际系统镜像。
- pytest public_release/public_settings/public_image_redaction/clone_materials共34 passed；Origin Node测试5 passed。线上public_smoke_check.py --factory退出0，backend_ready=true、assistant_configured=false、82个分辨率预设。
- 原节点无.git，仍需加正式源码Git元数据；发现旧node-update.tar.gz只有10个源码文件，无config/Key/outputs，属于可清理的旧部署归档。根系统盘30GB已用17GB，可用13GB。
- 上架表单已进第2步，标识shiying-ai-workbench-h3，GitHub luojiang419/shiying-ai-workbench，PyTorch2.12.1/CUDA13.0/30GB。账号暂无可选镜像；尚未提交审核。
- v8基于770e174：213项receipt，ZIP 1,085,082字节、SHA256 cba114fce591b811338a57d2d0b33a86f9a3ef7b1bee96ac1712a5bb19418147；发行目录独立pytest6 passed、Origin5 passed，已知Key扫描0。稳定代码推送独立GitHub64817a5并公开；178完成后再补最终改动。
- 云端已初始化/root/minimax-node/.git，使用无凭据HTTPS origin及本地bundle导入64817a5；只写Git元数据，未覆盖运行文件或重启。尚有文档/receipt/专属JS等11项已知差异，最终178部署统一对齐。
- 主站已换“炼丹师2444”，旧镜像image-b275bfa30c于15:53保存、23.28GB，早于17:08私有备份/脱敏；当前Art luojiang持有共享导入image-2531d260d8（18:45导入），无运行实例。已说明旧快照不能作为最终公版，正在等用户切换Art源账号保存新快照，发布目标仍luojiang。
- 随后用户明确暂停上传、只完成修复；保留旧镜像不改动。已删除config/public-maintenance.json，在线确认ready=true、assistant_configured=false、jobs=0、clone_tasks=0，证据outputs/public-release/maintenance-disabled.json。API/Comfy未停止或重启；不执行最终镜像清理或关机。
- 修复公开版watchdog错误探测已关闭图片API导致无法判断空闲：按edition选择任务接口，新增clone任务检查；4项单测通过。已仅重启gpu-runtime-watchdog；真实Linux空闲探测返回true。专属public-release.js和clone帮助文案已同步web/public-web并更新清单。
- 公网repair-online-check.json：ready=true、同源POST进入管理码校验401、恶意Origin403，不提交GPU任务。之后用户自行提交412ee7fa-7519-4bd1-90eb-b80aea9f9a56视频（10秒20步），正在运行；保护任务/素材，取消一切测试清理及API/Comfy重启。
- 本轮修复提交7f89aa7，未再push；现有公版模块770e174，独立GitHub稳定源码64817a5为暂停发布前已公开状态。已明确交接178聊天自行完成已授权有限静态部署，不再等本聊天镜像冻结；保留专属公开页面，不开放图片模型，不中断正在运行的用户任务。最终页面证据outputs/public-release/service-repaired.jpg。
