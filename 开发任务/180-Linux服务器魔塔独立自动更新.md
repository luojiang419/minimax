[CODEX_LONG_TASK_CONTINUE_V3]

# Linux服务器魔塔独立自动更新

状态：实现及本地验收完成，Linux完整依赖已公开发布并匿名校验，准备发布0.1.0应用包和云端实际升级。
下一步：完成最终构建及Linux latest发布；原节点首次安装独立更新器；通过左上角按钮执行0.0.0→0.1.0真实升级并验证自动重连。
TODO：应用发布、空闲bootstrap、真实网页升级/重启与数据保留验收、最终文档。
最近验证：92项相关回归通过，左上角文字按钮追加后单独浏览器用例通过；Linux实际节点完整依赖预检missing={}。21+项更新事务用例覆盖队列/上传等待、回退、中断恢复、平台和路径保护；Linux缺失/损坏补齐3项通过。
Branch/Commit：feat/node-monitor-and-clone-parity；基线e4d5e8d；2026-10-18已完成当日Git远程检查，不重复push。
阻塞：无。仅在当前聊天实施；保留配置/密钥/任务/素材/模型/运行环境，更新等待实际队列空闲，失败自动恢复。

## 验收标准

- Linux使用独立版本和魔塔通道，不覆盖Windows的updates/latest.json。
- 升级包为完整应用快照，保留启动入口、依赖补齐程序及完整scripts/h3-dependencies.json，支持跨版本直升，不打包模型、Python/ComfyUI运行环境或个人数据。
- 运行时自动检查及下载校验，界面可检查版本/进度和设置自动更新；空闲应用并自动重启相关服务；配置和生成结果完整保留。
- 拒绝错误平台、哈希不匹配及非法压缩路径；失败恢复旧应用和服务；不打断在途生成/上传。
- 发布前完成隔离集成和构建验证；魔塔匿名下载校验成功后最后更新Linux latest；原云节点端到端更新验收。

## 实现与发布准备

- Linux通道固定updates/linux/latest.json，独立版本0.1.0；Windows原通道不改。完整自用版声明edition=full，公开版marker存在时拒绝跨版自动切换。
- app/linux_updates.py为标准库独立事务引擎，deployment/linux_updater.py由Supervisor加载；独立进程可以停止/启动API并在成功后自退出加载新更新器。API提供管理入口保护、同源检查、在途POST登记和更新时阻止新生成。
- 左上角显示“检查更新”文字按钮，一次点击检查并请求空闲安装，不弹额外确认；设置页可以改更新策略。重启期间自动重连，以运行中API启动时固定的runtime version校验新版本，成功自动刷新页面。
- 此前云端14个模块的Linux差异及linux_native/qwen_node_profile已纳入共享源；Windows条件保持，相关图片/Qwen/任务存储回归通过，不从旧Linux快照覆盖最新功能。
- Linux完整依赖版本20261018-linux-1，ComfyUI0.39.0/Python3.12，共1078个节点文件和1027个后端/Python兼容文件。两个ZIP约14.5MB/72.8MB单独存放魔塔h3-deps目录，清单已发布；应用候选完整快照约1.4MB，不夹带模型、运行环境和用户配置。
- 扩展build_workbench.ps1/publish_modelscope_update.ps1的linux分支，依赖仍用build_h3_dependencies.py --linux及publish_h3_dependencies.ps1 -Feature linux；发布先验证不可变依赖及清单，再验证应用包，最后更新Linux latest。
