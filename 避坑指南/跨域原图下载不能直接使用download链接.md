# 跨域原图下载不能直接使用 download 链接

- 表现：图片生成页面点击“下载原图”后，整个图片页变成浏览器原图文档，找不到退出按钮；桌面嵌入页同样受影响。
- 根因：`a.href` 直接指向服务端图片，跨域时浏览器忽略 `download` 属性并执行链接导航。图片接口返回可直接预览的 PNG，没有强制附件响应；原来的页面已被替换，Esc 无法恢复原有图片查看器。
- 解决：下载入口改为原生按钮，先 `fetch` 原始文件，再创建 Blob URL 和临时下载链接，保留原始字节。下载期间禁用重复触发，捕获点击时的图片；失败只提示、不导航，恢复按钮后可重试；延时释放 Blob URL。桌面是唯一源码，使用 `scripts/sync_browser_workbench.py` 同步 Web 及资源哈希，并更新图片入口模块缓存键。
- 验证：隔离服务复现旧链接使 iframe 从图片页跳至另一端口的 PNG 文档，`#closeDialog` 数量变为 0。新增 `tests/test_image_studio_download_browser.py` 验证同源/跨域、独立/桌面嵌入页面、下载文件名和逐字节一致、下载后仍可打开及退出全屏、401/404/网络失败重试、无图片禁用、下载中切图和防重复请求。
- 回归命令：`python -m pytest -p tests.test_image_studio_viewer_browser tests/test_image_studio_download_browser.py tests/test_image_studio_viewer_browser.py tests/test_image_studio_pan_browser.py tests/test_browser_source_sync.py -q`。显式加载共享 fixture 模块，避免它同时作为测试文件收集时其他模块找不到 `studio`。
- 2026-10-31 结果：22 项回归全部通过（44.20 秒），JS 语法、Ruff、源码同步和 diff 空白检查通过；不调用 GPU，不提交生成任务。
