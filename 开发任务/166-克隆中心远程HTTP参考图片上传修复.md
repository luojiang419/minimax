[CODEX_LONG_TASK_CONTINUE_V3]

# 克隆中心远程 HTTP 参考图片上传修复

状态：已修正 Windows 云端克隆错误依赖本地 Python 的素材/生成链路；无本地服务集成验证通过，准备发布 0.4.134。
下一步：完成本地功能提交，统一版本并按标准流程发布 0.4.134，公开校验后交付。
TODO：0.4.134 构建、依赖公开校验、魔塔发布与 Git 交付。
最近验证：14 项浏览器/模板/资源检查通过（含两种桌面云引擎无 Python、刷新恢复、断网/503/400 重试、真实图片上传 API），扩展对比播放后两种云引擎再验收 2 passed；68 项 Node 交互/桥接通过；9 项 Rust 云媒体/对比检查通过。上一轮 UUID 修复仅覆盖远程 HTTP，不足以解决本轮 Windows 无服务问题。
Branch/Commit：`fix/clone-upload-error-recovery`；UUID 修复 `803eab7`，0.4.133 发布 `45a2660`。
GitHub：2026-10-18 已完成当日检查，本轮仅本地提交。
阻塞：无；保护原有 126 文档和未跟踪运行数据，不操作真实生成任务、不覆盖安装本机程序。

## 目标与验收

- 其他电脑通过 HTTP 访问工作台、切换云端模式后，上传参考视频再添加参考图片应正常显示、上传和编号。
- 克隆中心 iframe 不依赖主页面的全局兼容代码；图片标识、云端提交及服务检查在非安全上下文均可用。
- 在真实非 localhost HTTP 浏览器环境验证视频、图片、素材引用和云端消息协议；隔离所有后端及付费生成请求。
- 同步 Web 与桌面克隆页，验证既有交互，记录实际验证及交付边界。

## Windows 安装版闪现后消失的实际通路修复（2026-10-18）

- 用户确认 Windows 安装版、视频创作参考图正常而克隆始终失败、无可见报错。代码证明两页通路不同：视频创作读取 File 直接发云端；克隆先 POST 到本地 Python `/api/clone/assets`，失败时删除预览，只短暂 toast。因此预览视频并不等于视频素材上传成功，0.4.133 仅修 UUID 未解决无本地服务的桌面通路。
- Windows 两种云引擎经原生能力协商启用 `native-materials.js`：素材保存在 IndexedDB，以独立 ID 隔离本地 Python 素材；检查文件大小与图片解码，刷新/队列恢复继续读取 File，云端素材选择无需 Python 或 GPU 服务。Web 与本地生成保留已有 HTTP 通路。
- 父页后台队列读取素材，Rust/FFmpeg 原生裁剪用户选定的 2–15 秒区间，无助手使用与本地一致的六段编辑模板；启用助手时传入视频帧、图片及克隆约束，失败不静默发原文。提交沿用原有优云/账号云端接口与账户快照，未提交实际付费任务。
- 无本地服务时的历史素材回填、原片对比播放及导出桥接一并适配；既有本地/深度导出兼容。视频裁剪复用既有 FFmpeg（项目运行时或系统 PATH），不启动 Python；对比文件合成仍沿用已有辅助导出组件。
- 上传失败保留图片和引用，提供重试/移除，持续显示网络/HTTP/格式错误及服务地址；无效成功响应不能假装素材已就绪。清空或移除后忽略迟到上传响应。云端缓存素材切到本地时要求重新添加，避免无效 ID 提交。
- `tests/test_clone_native_cloud_browser.py`：实际 File/JPEG、IndexedDB、iframe、后台队列在本地 API 全部拒绝连接时完整验收两种云引擎；最终付费接口和原生 IPC 隔离，原生裁剪另用真实 Rust/FFmpeg 单测验证 1–3 秒区间为约 2 秒。刷新回填及原片对比播放正常，报告素材/编译请求均未访问 Python，截图已目视检查。
- `tests/test_clone_http_upload_browser.py`：除 HTTP/localhost 既有场景，新增断网、非 JSON 503、图片 400 拒绝后保留/重试，成功重试实际转交隔离 FastAPI 克隆路由，检查 JPEG 正确规范化为 PNG。未使用生产数据目录或重启现有服务。
- `tests/test_clone_native_material_template.py`：水彩、双图绑定、整个人物替换、仅服装四种默认模板与现有 Python 模板逐字一致。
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
