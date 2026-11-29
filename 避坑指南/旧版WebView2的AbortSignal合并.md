# 旧版 WebView2 的 AbortSignal 合并

- 表现：桌面工作台提示“服务状态读取失败：AbortSignal.any is not a function”，远端节点探测和作品读取也可能出现同类异常。
- 根因：安装机器的 WebView2 内核支持 AbortController 和 AbortSignal.timeout，但缺少 AbortSignal.any；状态请求在真正发出前即抛出异常。
- 处理：`performance.js` 的 `combineAbortSignals` 通过 AbortController 传递最先取消的原因，覆盖本机状态、节点探测和作品读取。保留 TimeoutError 与 AbortError 的区别，取消后移除转发监听。桌面资源嵌入 EXE，必须重新构建 EXE 并更新缓存标记，单独覆盖 JS 不生效。
- 验证：Node 单元测试和 Edge 浏览器回归显式禁用 AbortSignal.any，检查本机/节点状态、作品读取、超时后服务控制和刷新恢复；交付还须解包真实安装器验证包内资源。
