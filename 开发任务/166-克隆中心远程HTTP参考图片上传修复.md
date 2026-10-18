[CODEX_LONG_TASK_CONTINUE_V3]

# 克隆中心远程 HTTP 参考图片上传修复

状态：已完成 HTTP 非安全上下文复现、兼容修复、桌面同步及回归验收。
下一步：随下一次工作台更新发布；使用当前源码的 Web 服务刷新克隆页即可载入修复。
TODO：无代码遗留；未构建或发布安装包、未部署其他电脑。
最近验证：修改前真实远程 HTTP 来源报 `crypto.randomUUID is not a function`、图片数为 0；修改后 5 项浏览器/资源同步检查和 49 项 Node 交互测试通过，JS 语法、Ruff 与 diff 检查通过。
Branch/Commit：`fix/clone-http-reference-upload`，基于 `7bc1698`；实现与验收记录见本文件所在提交。
GitHub：2026-10-18 已完成当日检查，本轮仅本地提交。
阻塞：无；保护原有 126 文档和未跟踪运行数据，不操作真实生成任务，不发布安装包。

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
