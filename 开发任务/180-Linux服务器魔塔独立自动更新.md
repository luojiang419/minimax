[CODEX_LONG_TASK_CONTINUE_V3]

# Linux服务器魔塔独立自动更新

状态：全部完成，Linux0.1.3已发布并在原服务器真实安装，自动检测弹窗及两个选项均验收通过。
下一步：后续Linux更新继续使用同一完整发布链路；图片优化真实生成验收续记181文档。
TODO：无（本更新模块）。
最近验证：更新事务与浏览器29项通过；共享页面及依赖回归通过。真实自动检测0.1.3→选择下次更新→刷新不再提示且不安装→手动重开→立即更新→自动重连成功；213文件哈希、私有配置及既有图片核对通过。
Branch/Commit：feat/node-monitor-and-clone-parity；075a9b2弹窗及确认保护，e6e9ba2发行缓存修复。未推送Git；2026-10-18已完成当日Git远程检查，不重复push。
阻塞：无；原服务器Web/SSH恢复，当前无活动任务。全程仅当前聊天实施；配置/密钥/任务/素材/模型/运行环境保留。

## 验收标准

- Linux使用独立版本和魔塔通道，不覆盖Windows的updates/latest.json。
- 升级包为完整应用快照，保留启动入口、依赖补齐程序及完整scripts/h3-dependencies.json，支持跨版本直升，不打包模型、Python/ComfyUI运行环境或个人数据。
- 运行时自动检查及下载校验，界面可检查版本/进度和设置自动更新；空闲应用并自动重启相关服务；配置和生成结果完整保留。
- 拒绝错误平台、哈希不匹配及非法压缩路径；失败恢复旧应用和服务；不打断在途生成/上传。
- 发布前完成隔离集成和构建验证；魔塔匿名下载校验成功后最后更新Linux latest；原云节点端到端更新验收。

## 0.1.2自动检测与弹窗选择

- 用户最新要求覆盖原“一次检查直接安装”的交互：自动/手动检查均只下载校验，弹窗显示版本和说明，明确提供“立即更新/下次更新”；前者才确认空闲安装，后者及Esc对当前版本暂缓6小时，保存在当前浏览器，手动按钮可立即重开，更高版本仍提醒。
- 更新进程增加confirmed安装条件，阻止旧版遗留的自动安装pending直接执行；确认后继续保护任务/上传及故障恢复。自动检测周期保留6小时，设置文案改为自动检查并提示更新。
- 核心更新事务及浏览器29项通过；依赖与共享页面追加回归通过。共享公开版登录场景首轮动态模块加载失败，单项复跑通过；没有改动该登录流程。新模块Ruff及共享资源同步检查通过。
- CUA使用正式共享页面及本地隔离接口验证弹窗效果，截图outputs/linux-updates/update-dialog-local.png；此截图是本地验收，不冒充生产检测新版本。
- 原云服务器已开机，当前运行0.1.0；升级前基线保存outputs/linux-updates/prompt-update-before.json。API1368、Comfy1665、updater1371，记录私有配置哈希和既有图片ID以便升级后核对，不输出密钥。
- 经原网页入口真实0.1.0→0.1.2升级，213应用文件哈希与构建一致，私有配置哈希和既有图片ID保持。API2234、updater2312，Comfy1665保持；维护标记清除。证据prompt-update-after.json。
- 生产验收发现旧desktop-bridge入口命中浏览器缓存，仍导入无版本server-updates.js，导致设置文案仍是旧版。源文件及public-web镜像均为新代码，确认属于浏览器入口缓存。0.1.3在每次Linux构建固定给JS/CSS入口加发行版本缓存键，且更新模块按boot运行版本加载，避免未来发行再次依赖手工改缓存后缀。0.1.2不可变版本包不覆盖。
- 0.1.3统一构建发布成功，213文件、1,442,311字节，SHA256=081848166bb96704560bb4406c8d853df5ff6d29469a611f53ce688c6843b52d；完整依赖仍复用20261018-linux-1，公开应用/清单逐字节验证通过。
- 真实自动检测验收只把outputs/runtime/server-updates/state.json的checkedAt设为到期，未伪造清单或安装状态；独立更新器自动从魔塔下载0.1.3，pending记录install=false/automatic=true/confirmed=false，网页无需手动检查即弹窗。CUA点击“下次更新”后刷新，保持0.1.2且弹窗不重现；再从检查更新重开并点击立即更新，由独立更新器完成安装。
- 最终运行版本0.1.3，API2674、updater2738、Comfy1665保持；213应用文件与构建凭据一致，私有配置哈希及既有图片ID保持、维护标记清除。页面自动重连，入口自动变为/assets/desktop-bridge.js?v=linux-0.1.3，新版设置显示“自动检查并提示更新”。
- 生产证据：outputs/linux-updates/automatic-prompt-pending.json、update-dialog-production.png、prompt-update-after-013.json；发布证据release/linux/0.1.3/public-verification.json。未修改Windows发布通道，也未推送GitHub。

## 实现与发布准备

- Linux通道固定updates/linux/latest.json，独立版本0.1.0；Windows原通道不改。完整自用版声明edition=full，公开版marker存在时拒绝跨版自动切换。
- app/linux_updates.py为标准库独立事务引擎，deployment/linux_updater.py由Supervisor加载；独立进程可以停止/启动API并在成功后自退出加载新更新器。API提供管理入口保护、同源检查、在途POST登记和更新时阻止新生成。
- 左上角显示“检查更新”文字按钮，一次点击检查并请求空闲安装，不弹额外确认；设置页可以改更新策略。重启期间自动重连，以运行中API启动时固定的runtime version校验新版本，成功自动刷新页面。
- 此前云端14个模块的Linux差异及linux_native/qwen_node_profile已纳入共享源；Windows条件保持，相关图片/Qwen/任务存储回归通过，不从旧Linux快照覆盖最新功能。
- Linux完整依赖版本20261018-linux-1，ComfyUI0.39.0/Python3.12，共1078个节点文件和1027个后端/Python兼容文件。两个ZIP约14.5MB/72.8MB单独存放魔塔h3-deps目录，清单已发布；应用候选完整快照约1.4MB，不夹带模型、运行环境和用户配置。
- 扩展build_workbench.ps1/publish_modelscope_update.ps1的linux分支，依赖仍用build_h3_dependencies.py --linux及publish_h3_dependencies.ps1 -Feature linux；发布先验证不可变依赖及清单，再验证应用包，最后更新Linux latest。

## 实际发布与云端验收

- 魔塔依赖目录h3-deps/20261018-linux-1已发布两个完整ZIP及清单，匿名大小/SHA256一致。Linux0.1.0应用包1418212字节，SHA256为7eb7d888709f9c595d20b284ab75e7de520e812704ba81a4a3ece0c3fb6da7f5；208文件完整快照，依赖原有环境预检missing={}，应用升级没有重复下载模型或依赖。
- 应用发行及公开验证在release/linux/0.1.0-v2；Windows发布机的GBK默认编码与魔塔文本LF规范化差异已修复。初次清单586字节被魔塔规范为570字节，JSON语义相同；规范化本地清单后回读逐字节一致，未覆盖不可变版本ZIP。Windows原updates/latest.json哈希始终不变。
- 原节点bootstrap等待用户视频5e707dc4-cc06-44ec-bf42-406c7265b19e完成，API46246→58763引入入口，Comfy15472未动；首次仅配置手动模式以便真实按钮验收。独立linux-updater程序已纳入Supervisor。
- CUA本聊天独立Tab5实际显示左上角“检查更新”文字和Linux v0.0.0；点击后由独立进程下载/校验/备份/安装/重启，API58763→59000，更新器自退出重载为59065，Comfy15472保持。网页自动重连并刷新显示Linux v0.1.0；随后通过更新设置将策略保存为automatic。
- final-verification.json确认运行中API启动版本为0.1.0、全部208应用文件与构建包一致、助手/密钥/控制面板配置原始哈希全部保持、9条既有视频的实体输出仍存在、图片后端就绪、所有临时维护标记清除。Windows通道哈希与bootstrap前相同。
- 用户随后提交cbf5085c新任务正常生成时，再次点击检查更新返回latest/current=0.1.0、available=false，未再次重启服务。没有因验收创建额外GPU任务或清理用户内容。
- 证据：outputs/linux-updates/bootstrap.json、final-verification.json、windows-channel-before.json；before-update.jpg、after-update.jpg、automatic-updates.jpg、latest-version.jpg。实现/发布说明见deploy/compute-node/README.md，编码问题解法已记录避坑指南。
