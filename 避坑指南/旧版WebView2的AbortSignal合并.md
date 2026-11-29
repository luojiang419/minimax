# 旧版 WebView2 的 AbortSignal 合并

- 表现：桌面工作台提示“服务状态读取失败：AbortSignal.any is not a function”，远端节点探测和作品读取也可能出现同类异常。
- 根因：安装机器的 WebView2 内核支持 AbortController 和 AbortSignal.timeout，但缺少 AbortSignal.any；状态请求在真正发出前即抛出异常。
- 处理：`performance.js` 的 `combineAbortSignals` 通过 AbortController 传递最先取消的原因，覆盖本机状态、节点探测和作品读取。保留 TimeoutError 与 AbortError 的区别，取消后移除转发监听。桌面资源嵌入 EXE，必须重新构建 EXE 并更新缓存标记，单独覆盖 JS 不生效。
- 验证：Node 单元测试和 Edge 浏览器回归显式禁用 AbortSignal.any，检查本机/节点状态、作品读取、超时后服务控制和刷新恢复；交付还须解包真实安装器验证包内资源。

## 模型版本菜单的 Popover 兼容

- 后续表现：模型列表提示“读取模型失败”，异常指出 `.lad-variant-menu:popover-open` 不是合法选择器。
- 根因：同一旧内核也不支持 Popover API。轮询在请求模型目录前查询该伪类，版本菜单还调用 showPopover/hidePopover，单改查询无法修复交互。
- 处理：模型版本菜单改用旧内核支持的 dialog、showModal/close 和 open 属性；保留顶层显示、位置计算、键盘切换、Esc 和外部点击关闭。累计能力检查继续保护版本菜单开关、版本选择及下载确认，检查标识跟随新的兼容实现。
- 验证：真实浏览器同时禁用 AbortSignal.any、Popover 方法及 :popover-open 查询；检查 1280/540 px 下目录读取、菜单边界、焦点、选择版本与下载目标，并保留原有下载/取消/删除/重新下载回归。
