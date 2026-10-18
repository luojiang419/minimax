[CODEX_LONG_TASK_CONTINUE_V3]

# 克隆中心远程 HTTP 参考图片上传修复

状态：全部完成，修复已随工作台 0.4.133 发布魔塔，自动更新与安装包公开校验通过。
下一步：用户检查更新或下载安装包；本轮无开发及发布遗留。
TODO：无；未替用户覆盖安装本机程序或部署客户电脑。
最近验证：修复前真实 HTTP 来源捕获 UUID 异常、图片数为 0；修复后 5 项浏览器/资源同步及 49 项 Node 交互通过；发布检查 70 passed，版本资源同步 1 passed；Release/Inno 构建、完整依赖公开校验、完整安装包回下载 SHA-256、普通及防缓存清单和 Range 下载全部通过。
Branch/Commit：`release/workbench-0.4.133-modelscope`；修复提交 `803eab7`，发布变更见本文件所在提交，发布前基线为 0.4.132。
GitHub：2026-10-18 已完成当日检查，本轮仅本地提交。
阻塞：无；保护原有 126 文档和未跟踪运行数据，不操作真实生成任务、不覆盖安装本机程序。

## 目标与验收

- 其他电脑通过 HTTP 访问工作台、切换云端模式后，上传参考视频再添加参考图片应正常显示、上传和编号。
- 克隆中心 iframe 不依赖主页面的全局兼容代码；图片标识、云端提交及服务检查在非安全上下文均可用。
- 在真实非 localhost HTTP 浏览器环境验证视频、图片、素材引用和云端消息协议；隔离所有后端及付费生成请求。
- 同步 Web 与桌面克隆页，验证既有交互，记录实际验证及交付边界。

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
