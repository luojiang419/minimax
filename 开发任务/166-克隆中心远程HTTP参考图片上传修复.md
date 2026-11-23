[CODEX_LONG_TASK_CONTINUE_V3]

# 云端克隆素材、视频容量与错误反馈修复

状态：全部完成。云端 ETA 已部署生产 API/worker，0.4.137 已发布魔塔并切换自动更新入口；匿名完整回下载、公开清单、构建凭据及线上 API 镜像/HTTPS 健康检查均通过。
下一步：客户通过自动更新或魔塔安装包升级到 0.4.137，使用平台预计剩余时间；其他素材/任务恢复/账号隔离功能一并保留。
TODO：无，认证恢复、标准发布和全部交付验证已完成；不需要重复部署云端或创建付费测试任务。
最近验证：Node 62 passed、浏览器组合 9 passed、后台本机 25 passed/2 subtests、新镜像隔离 25 unittest 通过、发布依赖 70 passed；公网 health 200/CA 验证、数据库加密备份回解、构建凭据均通过。
Branch/Commit：`fix/cloud-h3-material-errors`；本轮实现 `999054f`（云端 ETA），此前 `f84c8d8`（账号隔离）、`12d59ea`（预览错误）。独立工作区 `D:\data\codex\work\cloud-h3-material-errors\minimax`，保护原共享目录并行任务。
GitHub：2026-10-18 已完成当日检查，本轮仅本地提交。
阻塞：无。用户提供既有 SDK 密钥文件后，已在内存中读取并向官方登录，核对目标账号；没有输出密钥、复制密钥文件或将其提交 Git。

## 目标与验收

- 其他电脑通过 HTTP 访问工作台、切换云端模式后，上传参考视频再添加参考图片应正常显示、上传和编号。
- 克隆中心 iframe 不依赖主页面的全局兼容代码；图片标识、云端提交及服务检查在非安全上下文均可用。
- 在真实非 localhost HTTP 浏览器环境验证视频、图片、素材引用和云端消息协议；隔离所有后端及付费生成请求。
- 同步 Web 与桌面克隆页，验证既有交互，记录实际验证及交付边界。

## 追加容量与云端错误要求（2026-10-18）

- 官方文档 `https://www.compshare.cn/docs/minimax-h3/api/minimax-h3-video-api` 公开回读确认：图片单个 30 MiB、视频单个 50 MiB、音频单个 15 MiB，Data URL JSON 请求体总共 72 MiB；平台将视频规范为 MP4/H.264、24 FPS、短边最多 720。证据 `.tmp/compshare-h3-docs/h3-video-api.txt`；之前 12 MiB 为工作台自身过严限制。
- 计划：合规文件原样保留，超限或整次请求预算不足时先用 CRF 17/slow 保质转码；仍超限则按时长与音频/容器开销计算双遍码率，最终校验实际大小，替代固定 4M/2M/1M 降档。短边 720、24 FPS 对齐平台有效输入，不放大低清片。
- 实际只读查询最新账号任务 `6d7505da-f8c7-427a-826c-3348e6d5f06c`：平台 API 仍为 `cancel_requested`、error 为 NULL；其优云上游 `01a14cb8-2fdc-78dd-bafb-b0367c9579e2` 已为 `blocked`，error.code=`generation_failed`，完整原因与用户提供的一致。严格仅输出任务状态/错误，没有打印登录或 API 凭据；诊断会话退出，不重放该请求。
- 根因：worker 只识别 failed/cancelled，漏掉实际 blocked；取消异常也会导致跳过查询。客户端未知状态统一 running，再次漏掉 blocked，且未对失败记录终止时间/弹窗。
- 修复需保留完整错误原文，通过主页面居中 dialog 显示（含克隆 iframe），支持滚动和复制；失败停止计时，状态网络错误不能伪装成终态，也不自动重试生成。终态资金释放继续走原有加锁/幂等流水，验证不重复退款。

### 已完成实现与部署

- `cloud-h3.js` 区分 50 MiB 单视频和 72 MiB 请求体，以 Base64 的 4/3 膨胀计算预算并预留 JSON/提示词空间；合规文件保留，多个合规文件合并超限时自动重新分配视频预算。图片超过容量时在浏览器保质重编码，PNG 保留透明度。
- Rust 原生裁剪/转码和 Python 云参考副本均改为 CRF 17 + slow，短边不放大且最多 720、24 FPS；必要时按片长、音频与容器开销计算双遍码率，实测大小超预算才微调重试。旧低质量缓存改用新的 `hq50` 文件名。真实转码强制 256 KiB/512 KiB 预算测试通过；20 MiB 不再被旧 12 MiB 门槛误压缩。
- `cloud-errors.js/css` 在主窗口中央显示完整错误文本，支持滚动/复制/再次查看；错误作为 textContent，测试 HTML 注入不会执行。通知去重并持久化，恢复启动时补报近一天未读失败。两种云模式都验证 running → blocked 后停止计时、停止终态轮询，关闭后不反复弹窗。
- 后台提交错误保留 HTTP 响应体的上游原因；`blocked` 等实际失败终态规范为 failed，取消失败仍查询状态，终态更新加锁且拒绝覆盖已完成状态。后台独立提交 `db4b49a`。
- 2026-10-18 已将生产 `115.231.35.105:8443` 的 worker 修复，API 容器保持不变，公网 `/health` HTTP 200，real/real。任务 `6d7505da-f8c7-427a-826c-3348e6d5f06c` 已 failed，完整审核原因保留，180 预占积分释放一次、charged_points=0；没有重放该生成请求。
- 部署前核对原 worker/upstream 与 Git 基线哈希，保存源码、原镜像 ID 和数据库快照；数据库以 DPAPI 加密落盘并回解验证 PostgreSQL 表结构。最终 worker 镜像内在无网络、无生产数据库/私有素材挂载条件下运行 22 项账户/上游测试。最终重启前短暂锁定任务提交入口，确认没有 submitting 请求后切换 worker；不终止在途付费提交。
- 生产备份 `/www/APP/QWEN2.1/rollback/cloud-terminal-20261018T022652Z`；本机证据 `.tmp/cloud-terminal-166-20261018T022652Z/`，包含加密数据库、前后验证、最终镜像测试日志及公网健康检查。最终 worker SHA-256 `49dfea68dceb65b4c6bfc98cc8cf96ea60951d777f1a11436f1ed4c9540270a1`，upstream SHA-256 `21d3f9b12f83ab18f1180c364b41799110dd1b83d6eef848e662f87c90fcbe80`，与 `db4b49a` 一致。
- 并行 168 新服务器镜像的原快照早于此补丁，本轮未操作该新机、未切换客户端入口；未来启用镜像前须同步 `db4b49a` 的 worker/upstream 并核验 blocked 处理，避免恢复旧问题。
- 最终验证日志：`.tmp/cloud-h3-final-browser-api.log`（72 passed）、`.tmp/cloud-worker-terminal-tests.log`（22 passed、2 subtests）、`.tmp/cloud-h3-final-node.log`（69 passed）、`.tmp/cloud-media-quality-rust.log`（5 passed）、`.tmp/workbench-tests-0.4.134-final.log`（70 passed）。弹窗截图 `outputs/cloud-error-feedback/`；无本地服务素材证据 `outputs/clone-native-cloud-validation/`。

## Windows 安装版闪现后消失的实际通路修复（2026-10-18）

- 用户确认 Windows 安装版、视频创作参考图正常而克隆始终失败、无可见报错。代码证明两页通路不同：视频创作读取 File 直接发云端；克隆先 POST 到本地 Python `/api/clone/assets`，失败时删除预览，只短暂 toast。因此预览视频并不等于视频素材上传成功，0.4.133 仅修 UUID 未解决无本地服务的桌面通路。
- Windows 两种云引擎经原生能力协商启用 `native-materials.js`：素材保存在 IndexedDB，以独立 ID 隔离本地 Python 素材；检查文件大小与图片解码，刷新/队列恢复继续读取 File，云端素材选择无需 Python 或 GPU 服务。Web 与本地生成保留已有 HTTP 通路。
- 父页后台队列读取素材，Rust/FFmpeg 原生裁剪用户选定的 2–15 秒区间，无助手使用与本地一致的六段编辑模板；启用助手时传入视频帧、图片及克隆约束，失败不静默发原文。提交沿用原有优云/账号云端接口与账户快照，未提交实际付费任务。
- 无本地服务时的历史素材回填、原片对比播放及导出桥接一并适配；既有本地/深度导出兼容。视频裁剪复用既有 FFmpeg（项目运行时或系统 PATH），不启动 Python；对比文件合成仍沿用已有辅助导出组件。
- 上传失败保留图片和引用，提供重试/移除，持续显示网络/HTTP/格式错误及服务地址；无效成功响应不能假装素材已就绪。清空或移除后忽略迟到上传响应。云端缓存素材切到本地时要求重新添加，避免无效 ID 提交。
- `tests/test_clone_native_cloud_browser.py`：实际 File/JPEG、IndexedDB、iframe、后台队列在本地 API 全部拒绝连接时完整验收两种云引擎；最终付费接口和原生 IPC 隔离，原生裁剪另用真实 Rust/FFmpeg 单测验证 1–3 秒区间为约 2 秒。刷新回填及原片对比播放正常，报告素材/编译请求均未访问 Python，截图已目视检查。
- `tests/test_clone_http_upload_browser.py`：除 HTTP/localhost 既有场景，新增断网、非 JSON 503、图片 400 拒绝后保留/重试，成功重试实际转交隔离 FastAPI 克隆路由，检查 JPEG 正确规范化为 PNG。未使用生产数据目录或重启现有服务。
- `tests/test_clone_native_material_template.py`：水彩、双图绑定、整个人物替换、仅服装、否定替换、不要只换脸和英文属性编辑七种默认模板与现有 Python 模板逐字一致。
- 67 项既有 Node 检查及新增原生导出桥接共 68 passed；Rust 云媒体 4 passed、对比 5 passed。JS 语法、Ruff、同步及 diff 检查通过。浏览器报告在 `outputs/clone-native-cloud-validation/`；测试日志 `.tmp/clone-native-browser-final.log`、`.tmp/clone-native-node.log`、`.tmp/clone-native-rust-media.log`、`.tmp/clone-native-rust-test-final.log`。
- 额外跑旧后台批次时，9 passed、1 failed：`test_web_video_background_preparation_uses_original_snapshot` 使用旧页面 `#prompt`，但 `/web-policy` 夹具返回已在此前任务切换为共享界面的 `web/index.html`，该 ID 原本已不存在；本轮未修改 Web 界面结构、不扩展修复旧夹具。相关桌面克隆后台用例通过。

## 根因与修复

- `crypto.randomUUID()` 只在安全上下文提供，localhost HTTP 属于可信来源，其他电脑通过普通 HTTP 主机名/IP 访问时不提供该方法。视频导入不创建 UUID；参考图在发起上传前创建素材 key，因此异步函数直接异常，既无素材卡也没有图片上传请求。
- 主页面 `web/desktop-bridge.js` 已兼容此限制，但 iframe 有独立全局对象，不继承父页修改；云端模式仍走同一克隆素材导入入口。
- `web/clone-center/app.js` 使用与主页面一致、基于 `crypto.getRandomValues()` 的 UUID v4 兼容实现，保留原生方法。一起覆盖图片导入、历史素材恢复、云端提交/超分/对比消息 nonce，以及导入模块的生成服务检查。
- 更新克隆页 app.js 缓存标记，用既有 `sync-clone-center.mjs` 同步桌面副本。未改后端、生成模型、正式版本或发布依赖。

## 验证与证据

- 新增 `tests/test_clone_http_upload_browser.py`：Edge 使用 DNS 映射将非 localhost 的 `clone-client.test` 指向隔离服务，浏览器真实判定 `isSecureContext=false`，父页没有 UUID 补丁；同时验证 localhost 原生 UUID 路径。
- 修改前 `7bc1698` 的脚本在同一来源实测报错 `crypto.randomUUID is not a function`，图片卡为 0；基线记录 `outputs/clone-http-upload-validation/baseline.json`。
- 修复后通过真实文件选择入口上传视频和两张同名图片，验证唯一素材 key、P1/P2、图片重排后提示词引用更新、生成服务消息往返和云端提交的素材 ID 顺序。使用隔离模拟接口，未调用实际付费生成。两种来源的截图和 JSON 均在 `outputs/clone-http-upload-validation/`，已目视核对远程 HTTP 截图。
- `python -m pytest tests/test_clone_cloud_payload_browser.py tests/test_clone_parameters_browser.py tests/test_clone_http_upload_browser.py -q`：4 passed。
- `python -m pytest tests/test_browser_workbench_api.py::test_shared_page_and_runtime_are_exact_generated_source -q`：1 passed。
- `node --test tests/test_clone_ui_runtime.mjs`：49 passed；Web/桌面 JS 语法和字节同步检查通过。
- 问题适用于普通 HTTP 远程访问；本轮未取得出问题客户机器的日志，不把此复现当作所有远程上传失败的唯一原因。旧安装版需后续更新，源码修复不会自动改写其他电脑程序。

## 工作台 0.4.133 魔塔发布（用户追加授权）

- 统一 npm/Tauri/Rust、锁文件、可见版本与 WebView 缓存标记，保持完整跨版本自动补齐清单及启动入口，不改变依赖版本、不夹带大型运行时。
- 发布前公开清单版本为 0.4.132，0.4.133 安装包地址 HTTP 404；记录 `.tmp/modelscope-verify-0.4.133/latest-before.json`。
- `python -m pytest tests/test_h3_release_contract.py tests/test_h3_dependencies.py tests/test_qwen_dependencies.py tests/test_image_studio.py -q`：70 passed；版本同步后的共享资源检查另为 1 passed。
- 由 `scripts/installer/build_workbench.ps1` 构建，Rust Release 耗时 2m10s。EXE 和安装包 ProductVersion 均为 0.4.133；构建日志 `.tmp/workbench-build-0.4.133.log`。
- 安装包 `release/workbench-upgrade-0.4.133/MiniMax-H3-Workbench-Setup-0.4.133.exe`，6,136,341 字节，SHA-256 `4eaaacd32ff966f21dd3ded791e803d1287e0dbdb97d943d12ef99e62bf2ca6a`。
- `h3-build-receipt.json` 完整快照为 true，H3 清单 SHA-256 `03b677b6c5245fdacdd3f7fcc9ebd672ceec13cc08cd7056f9940b497f0906cd`；构建校验通过。
- 发布使用 `scripts/installer/publish_modelscope_update.ps1`，日志 `.tmp/workbench-publish-0.4.133.log`；复用 H3 `20261016-1`、Qwen `20261017-1` 和透明背景 `20261017-background-2`，执行公开下载校验后才上传安装包及更新入口。
- 标准发布流程已全部完成。依赖验证记录为升级目录 `h3-dependencies-verification.json`、`.tmp/h3-dependencies-20261017-1-verified.json`、`.tmp/qwen21-models-verified.json` 和 `.tmp/h3-dependencies-20261017-background-2-verified.json`；透明背景模型 4 个文件通过校验，未重复上传既有依赖。
- 安装包上传后，匿名完整下载校验大小和 SHA-256，记录升级目录 `public-installer-verification.json`，确认匹配后才更新 `updates/latest.json`。
- 2026-10-18 09:36:30（Asia/Shanghai）公开验证：普通/防缓存更新清单均 HTTP 200、版本为 0.4.133、内容与本地完全一致；安装包 Range 返回 HTTP 206、文件头 MZ、总大小 6,136,341。记录升级目录 `public-verification.json`。发布后构建凭据复核再次通过。
- [安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.133/MiniMax-H3-Workbench-Setup-0.4.133.exe)
- [自动更新清单](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json)
- 未在本机运行安装器、替换已安装程序、重启生成服务或操作真实付费任务；保留原有用户改动。按当天规则仅本地 Git 提交，未推送 GitHub。


## 中文错误、任务恢复及节点归档（追加要求）

- 优云公开 GPU 错误表、模型通用错误表、H3 与 Qwen 图片审核码共 30 条已内置到 `cloud-error-zh.js`，各条保留官方来源；公开表无法枚举自由文本，补充 HTTP 状态和动态原因匹配，未收录英文使用中文兜底，原文保存 `error_raw`/诊断。此次真人面部与性暗示内容审核原因完整按平台判定翻译中文，不提供规避建议。弹窗、任务卡、提交错误、克隆提示及账号页错误共用中文模块，不调用外部翻译服务。
- 云任务先从磁盘恢复再启动队列/轮询。新增原生逐条合并、写盘同步、原子替换及有效历史备份，保留完整任务记录，不再仅存 100 条；页面列表仍展示最近 100 条。个人优云与账号平台成功提交在 IPC 返回前保存回执；JS 收到后等待落盘再完成提交队列，稳定 requestId 用作平台幂等键及回执关联。优云个人接口提交不确定时不重发，使用官方分页历史补回任务。
- 切页先渲染本机缓存，云端查询与成片下载分开；下载限并发 2、失败退避 30 秒，不阻塞状态/列表。切换模式、页面或托盘隐藏后仍跟踪已登记远端任务；真正退出期间无法下载，重开恢复。云端终态中文原因停止等待，已保存结果优先使用本机文件。
- 远程节点按节点地址、任务类型、任务 ID 独立保存，视频/克隆/图片批次均覆盖。提交前登记来源、提交后立即记录；老版本节点也通过既有历史/活动/图片接口补查，切换节点后继续同步原节点。仅归档本机连接期间产生或已登记的任务及活动任务，节点自身本地模式不强制下载自身输出。超过列表窗口的活动任务单条补查。
- 节点成片无需保存对话框自动归档 `outputs/web`；来源哈希命名避免节点重名，校验长度及 MP4/图片头、临时下载后原子完成、原生回执落盘，不将 HTML 错误页当作品。本机作品库可在节点断线后展示和播放，可另存、打开路径或仅删除本机副本。尚未下载且节点已经关机的作品，需要节点恢复后才能补存，不能宣称客户端关闭期间仍完成下载。
- 新增回归覆盖：公开码中文兜底、原文诊断保留、节点来源隔离、批量图片/克隆归档、下载不阻塞状态、缓存丢失后从磁盘恢复、节点断线本机预览、损坏主记录恢复有效备份。纯原生归档使用本地 HTTP 真下载验证，生成接口全部隔离，未提交新付费任务。

- 最终追加验证：`.tmp/cloud-recovery-browser-verified.log` 为 18 passed（包含真实切页/重载、下载挂起仍显示终态、本机缓存丢失后磁盘恢复、云历史补回、节点离线本机媒体、原生素材上传、中文弹窗及后台队列）；`.tmp/cloud-recovery-node-final.log` 为 65 passed；`.tmp/task-recovery-rust-final.log` 为 64 passed、5 ignored；`.tmp/workbench-release-0.4.134-final.log` 为 70 passed。参数浮层初次批量运行未加载 page fixture，显式加载既有 fixture 插件后单项及最终批量均通过，未修改无关参数实现。
- Ruff 对新增/修改的两个浏览器测试通过；`app/server.py` 检查忽略其原有 E402 延迟导入，其余规则通过。`git diff --check` 与资源同步通过。`outputs/cloud-error-feedback/platform_h3.png` 已核对实际中文审核理由居中、可复制；`outputs/task-recovery/node-offline.png` 已核对断线后本机成片预览，UI/IPC 为隔离验收，原生真实文件下载另由 Rust 本地 HTTP 测试覆盖。
- 发布预检：远端 latest 仍 0.4.133，0.4.134 安装包 HEAD 404；证据 `.tmp/modelscope-latest-before-134-final.json`。最终构建使用唯一标准脚本，日志 `.tmp/workbench-build-0.4.134-persistent-final.log`，早期安装包不得发布。


## 0.4.134 最终发布

- 标准构建 `scripts/installer/build_workbench.ps1` 成功，Rust release 2m05s；安装包 ProductVersion 为 0.4.134，完整依赖清单及启动文件凭据检查通过。
- 标准发布 `scripts/installer/publish_modelscope_update.ps1` 成功，复用已发布 H3 `20261016-1`、Qwen `20261017-1`、透明背景 `20261017-background-2`，公开清单/依赖下载验证通过，未重复上传未变依赖。没有绕过发布约束。
- 安装包 6,200,233 字节，SHA-256 `78d8c6e16298c0e26a1547c0bb7e18af58d9218b7a1a8a7b699576b9d39b65bd`。上传后先匿名完整回下载确认大小和哈希一致，最后更新 `updates/latest.json`。构建、发布日志分别为 `.tmp/workbench-build-0.4.134-persistent-final.log`、`.tmp/workbench-publish-0.4.134-persistent-final.log`。
- 2026-10-18 11:26:49（Asia/Shanghai）公开普通和防缓存更新清单均 HTTP 200、版本 0.4.134、与本地完全一致；安装包 Range HTTP 206、MZ 文件头、总长度正确。完整回下载记录 `release/workbench-upgrade-0.4.134/public-installer-verification.json`，额外公开验证 `public-verification.json`，日志 `.tmp/workbench-public-0.4.134-persistent-final.log`。发布后构建凭据复核再次通过。
- [安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.134/MiniMax-H3-Workbench-Setup-0.4.134.exe)；[自动更新清单](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json)。
- 未在本机运行安装器、覆盖当前已安装程序或提交新的付费生成；没有推送 GitHub，保留共享运行时及并行任务。代码主要为 `cloud-error-zh.js`、`cloud-h3.js`、`remote-tasks.js`、`demo-runtime.js`、原生 `state_store.rs`/`remote_archive.rs`/云端提交回执，以及两种内嵌页面的任务登记桥接；共享浏览器资源同步完成。


## 用户调整：失败原因放在预览区（0.4.135）

- 最新要求替代之前的居中弹窗方案：取消自动、历史恢复和卡片点击的错误 dialog，移除 `CloudErrorCenter`；任务失败不切页、不切换用户正在查看的任务、不抢输入焦点。
- 主页面点击失败任务卡片，中文原因在原有中央视频预览框内显示；卡片只提示“点击查看失败原因”。长文本在预览内滚动，支持选择和“复制原因”，隐藏失败预览中的播放图标/进度条。
- 克隆中心点击失败卡片在自己的画面预览内显示，不再请求父窗口弹框；选中任务结束后停止进度/计时，切回原视频后轮询不会强行重新显示失败原因。支持键盘选择，创作输入和焦点不受干扰。
- 同时修复已翻译中文原因再次读取时被 `generation_failed` 通用码覆盖的问题，保留完整中文审核细节；原文仍留在诊断字段。
- Node 54 项通过（`.tmp/inline-failure-node-final.log`）；浏览器组合 7 项通过，最终两种云引擎覆盖主页面/克隆预览、焦点、选择切换、复制、长文本滚动与脚本不执行检查均通过（`.tmp/inline-failure-preview-final.log`）；发布约束 70 项通过（`.tmp/inline-failure-release-checks.log`）。`outputs/cloud-error-feedback-inline/` 主页面和克隆截图已目视核对。
- 版本统一为 0.4.135，WebView 缓存标记同步。公开预检 latest=0.4.134，0.4.135 安装包 HEAD=404；未覆盖已发布的 0.4.134。


### 0.4.135 交付记录

- 标准构建脚本成功，Rust release 2m01s，完整依赖清单/启动入口凭据检查通过。日志 `.tmp/workbench-build-0.4.135-inline-errors.log`。
- 标准发布脚本成功，复用原有 H3/Qwen/透明背景依赖版本并执行公开下载检查；安装包完整匿名回下载大小和 SHA-256 一致后才更新 latest。日志 `.tmp/workbench-publish-0.4.135-inline-errors.log`。
- 安装包 6,199,827 字节，SHA-256 `4f55236b220012c5df4b9d01f3f5946a32e0859b4a368ea172cfd476020221e7`。2026-10-18 11:38:17（Asia/Shanghai）普通/防缓存 latest 均 HTTP 200、0.4.135、与本地完全一致；安装包 Range HTTP 206、MZ 文件头和总长度正确；发布后构建凭据再次复核通过。
- 公开验证 `release/workbench-upgrade-0.4.135/public-installer-verification.json`、`public-verification.json`，日志 `.tmp/workbench-public-0.4.135-inline-errors.log`。没有运行本机安装器、覆盖已装软件、重启生成服务或提交付费任务；仅本地 Git 提交，未推送 GitHub。
- [安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.135/MiniMax-H3-Workbench-Setup-0.4.135.exe)；本轮预览截图 `outputs/cloud-error-feedback-inline/platform_h3.png` 与 `platform_h3-clone.png`。


## 用户追加：只显示当前登录用户（0.4.136）

- 服务端 `/jobs` 本来就按 `CloudJob.user_id == current.id` 查询，没有调用运营端全量任务接口。发现客户端存在三条混入通路：个人优云 Key 公司级历史全量导入、跨账号缓存/离线成片缺少完整过滤、账号切换时迟到返回按切换后的 ownerId 重新标记。已补齐。
- 账号云任务、准备队列和已下载原片/超分都要求明确匹配当前登录 user ID。退出登录、切账号时同步清除任务卡片、作品列表、任务菜单、全屏/提示词查看和克隆结果预览；原有磁盘记录保留，切回原账号可恢复。未登录/归属未知不展示，绝不自动改归属。
- 登录、刷新凭据、退出通过跨窗口认证锁串行处理；请求捕获会话代次，迟到列表、旧 401 和旧自动登录结果不能覆盖新账号。后台准备队列只执行当前身份匹配的任务，其他账号的未提交快照继续保留但不显示/执行。
- 停止自动调用个人优云公司级历史接口，因公开返回不含可核验的本地登录用户身份，无法安全区分共享公司用户。个人 Key 只同步本机已有提交回执、同一 Key SHA-256 指纹及同一已知账号的任务；原生提交回执在 IPC 返回前落盘。指纹不暴露 Key。历史中未知来源、旧全量导入记录不自动认领，账号云仍通过本用户 `/jobs` 自动恢复已提交任务。
- 作品库在原生枚举阶段按所有者过滤后再分页，避免旧文件混入或总数泄露；客户端也过滤缓存元数据和旧云文件。云模式不混入本机/节点其他来源任务。新增 Rust 临时目录双用户文件分页测试，不改真实 outputs/config。
- 验证：Node 56 passed；浏览器组合 11 passed，并追加克隆结果清除的双账号测试 1 passed；后台/上游 23 passed、2 subtests；Rust 66 passed、5 ignored；发布依赖 70 passed。日志为 `.tmp/cloud-account-scope-node-final.log`、`cloud-account-scope-browser-final.log`、`cloud-account-isolation-final.log`、`cloud-account-scope-api-final.log`、`cloud-account-scope-rust-all.log`、`cloud-account-scope-release.log`。Ruff 与同步/diff 检查通过。
- 额外完整运营端联调脚本在未修改的运营“异常任务”核对流程 `#reviewEvidence` 超时，未宣称其全通过；此前用户注册/登录/找回/充值步骤已执行。保留 `.tmp/cloud-account-real-ui.log`，不扩展修改无关运营页面。

- 聚焦真实用户接口/页面的 `tests/test_cloud_user_credits_browser.py` 全流程通过（注册、登录、运营查询、赠送积分响应丢失后重试、余额不足、流水和用户余额同步），证据 `.tmp/cloud-account-real-user-ui.log`。无需部署云 API，生产 `/jobs` 用户过滤原本正确；本轮修复客户端读取和展示范围。


### 0.4.136 最终交付

- 标准构建成功，Rust release 1m58s；完整依赖清单/启动入口构建凭据通过。标准发布脚本复用原有 H3/Qwen/背景依赖，公开下载核验完成后上传安装包，完整回下载一致后才切换 latest。日志 `.tmp/workbench-build-0.4.136-account-scope.log`、`.tmp/workbench-publish-0.4.136-account-scope.log`。
- 安装包 6,204,948 字节，SHA-256 `0eb054678458633afb5bbe6b8145e0867e16f53cae35d0bc4f15eec234a85073`。2026-10-18 11:56:14（Asia/Shanghai）普通/防缓存 latest 均 HTTP 200、0.4.136 且与本地完全一致；安装包 Range HTTP 206、MZ、长度正确；最终构建凭据复核再次通过。证据 `release/workbench-upgrade-0.4.136/public-installer-verification.json`、`public-verification.json` 和 `.tmp/workbench-public-0.4.136-account-scope.log`。
- [安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.136/MiniMax-H3-Workbench-Setup-0.4.136.exe)。本轮没有部署云 API（既有服务端本已按用户过滤），没有运行本机安装器或提交真实付费生成。仅本地 Git 提交，未推送 GitHub；保留原运行数据和并行任务。


## 追加：云端生成预计剩余时间（0.4.137）

- 官方单任务接口 `GET https://cp.compshare.cn/minimax/v2/query/video_generation/{task_id}` 已提供 `task.estimated_remaining_seconds`，单位秒，终态为 0；会动态估算排队、提示词优化、生成、上传、超分等所有剩余阶段，并非完成时间承诺。2026-10-18 新鲜回读证据 `.tmp/h3-eta-official.json`，修正先前口头“终态 null”为官方的 0。
- 账号云无需另造上游接口：worker 保留平台估计及 `eta_updated_at`，现有用户鉴权的 `/jobs` 和 `/jobs/{id}` 透传。数据库新增两个可空兼容列，保持 schema 5，旧镜像可忽略附加列回滚；重复迁移及已有用户记录保留已验证。终态 API 返回 0，未提供/无效估计为 null；不改资金结算或状态规范逻辑。
- 个人 Key 与账号云通过同一预览组件展示“平台预计还需约 X 分钟”、预计完成时刻、已用时间和动态估计说明；快照倒计时不伪造采样百分比。缺失、超过 90 秒未更新、预计时间已过和终态均分别处理。云端与克隆预览隐藏伪采样百分比/进度，错误仍在选中任务的预览区。用户隔离继续覆盖新增字段。
- 本轮验证：Node 62 passed；后端本机 25 passed/2 subtests，新镜像隔离无网络/无生产数据下 25 项 unittest 通过；浏览器组合 9 passed（两种云引擎主页面/克隆 ETA、终态停止、账号隔离、任务恢复和原生素材）；发布依赖 70 passed。日志 `.tmp/cloud-eta-node-final.log`、`.tmp/cloud-eta-api-initial.log`、`.tmp/cloud-eta-browser-final.log`、`.tmp/cloud-eta-release.log`。`outputs/cloud-eta/platform_h3.png` 与克隆截图已目视核对。Ruff 通过，app.py 忽略原有未使用 access_token 导入 F401，未扩展整理旧代码。
- 生产 API/worker 已部署：先核对 app/db/worker/upstream 与 Git 基线逐文件一致，保存源码、旧镜像标签及数据库备份，本机快照 DPAPI 加密并回解/哈希/表结构验证；新镜像隔离测试后应用附加列迁移。在独立容器持表 SHARE 锁、确认 submitting=0 后更新 worker，不打断付费 POST；随后滚动更新 API。没有取消或重发任何真实任务。
- 生产备份 `/www/APP/QWEN2.1/rollback/cloud-eta-20261018T040902Z`；证据 `.tmp/cloud-eta-166-20261018T040902Z/`（isolated-tests、migration、production-verification、final-verification、before、加密数据库），部署日志 `.tmp/cloud-eta-deploy.log`。公网 HTTPS health 200，使用应用 CA 正常校验证书；real/real。当前没有已保存估计值的真实任务，未为验证创建付费生成；API 字段及 worker 本机/隔离往返均已验证。
- 并行镜像 168 后续启用前应同步本轮四个云服务文件并应用 ETA 可选列，不能只复用早期 worker 终态补丁。客户端为 0.4.137，标准构建中；先前已发布版本不覆盖。


### 0.4.137 构建及发布认证阻塞

- 标准构建成功，Rust release 2m10s；安装包 ProductVersion/清单 0.4.137，6,206,851 字节，SHA-256 `becafcf55f3f15c8e7cdc1f190773001b580192daff02d59251bfde739571714`。构建凭据最终复核通过。日志 `.tmp/workbench-build-0.4.137-cloud-eta.log`。
- 标准发布脚本已通过完整依赖/公开模型校验，但安装包上传在 SDK 认证阶段报 `No credentials found`，尚未上传 0.4.137、未改 latest。日志 `.tmp/workbench-publish-0.4.137-cloud-eta.log`。不要把本地 latest.json 或构建成功当成已公开发布。
- 验证本机原有 m_session_id 于 2026-10-18 12:11:09+08:00 到期；缓存 GitAccessToken 存在，但向官方 SDK 登录接口刷新返回 400（未输出 Token）；无 MODELSCOPE_API_TOKEN。临时浏览器检查同样未登录，已关闭检查页。元数据证据 `.tmp/cloud-eta-modelscope-auth-status.json`。
- 已请用户在本机执行 `modelscope login --token <SDK Token> --endpoint https://modelscope.cn`，不需要把 Token 发到聊天。恢复后执行 `pwsh -NoProfile -File scripts/installer/publish_modelscope_update.ps1 -OutputPath release/workbench-upgrade-0.4.137`，然后 `python .tmp/verify-workbench-0.4.137.py`。API 和 worker 已成功部署，无须重跑 `.tmp/deploy_cloud_eta_166.py`。
- 本地安装包：`release/workbench-upgrade-0.4.137/MiniMax-H3-Workbench-Setup-0.4.137.exe`；截图 `outputs/cloud-eta/platform_h3.png`、`platform_h3-clone.png`。源代码实现已提交 `999054f`，未推送 GitHub。


### 0.4.137 认证恢复及最终发布完成

- 用户明确指定 `DOC/魔塔.txt` 后，从原工作区该文件读取唯一 SDK Token，仅在内存使用；向官方 `https://modelscope.cn` 登录成功，仓库账号匹配 `jiangjiang419`。未将密钥打印到工具输出、写入临时脚本、复制到开发工作区或提交 Git。
- 再次确认公开 latest=0.4.136，使用标准 `publish_modelscope_update.ps1` 完整验证依赖、上传安装包、匿名完整回下载校验 SHA-256，最后切换 latest 到 0.4.137。日志 `.tmp/workbench-publish-0.4.137-authenticated.log`。原先认证失败记录保留，已不是阻塞。
- 2026-10-18 12:30:06（Asia/Shanghai）普通/防缓存 latest 均 HTTP 200、0.4.137，内容与本地完全一致；安装包 Range HTTP 206，MZ 头及总长度正确。安装包 6,206,851 字节，SHA-256 `becafcf55f3f15c8e7cdc1f190773001b580192daff02d59251bfde739571714`，完整匿名回下载匹配；发布后构建凭据复核再次通过。
- 新增交付时线上检查：实际运行 API 容器内四个云服务文件 SHA-256 与已隔离测试的 ETA 部署完全一致；公网 HTTPS health 200、应用 CA 验证通过、real/real。没有再次部署、迁移、取消或提交任何真实生成。
- 证据：`release/workbench-upgrade-0.4.137/public-installer-verification.json`、`public-verification.json`、`backend-final-verification.json`；额外日志 `.tmp/workbench-public-0.4.137-authenticated.log`。
- [安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.137/MiniMax-H3-Workbench-Setup-0.4.137.exe)；[自动更新入口](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json)。未运行本机安装器或推送 GitHub，保护其他并行任务。
