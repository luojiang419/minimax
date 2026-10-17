# Web 跨文档过渡正常中止也会产生未处理异常

表现：Edge 从 Web 首页跳转图片或克隆页面时，浏览器报 `Transition was aborted because of invalid state. ViewTransition opt-in disabled`；页面实际能打开，Playwright 的 `pageerror` 仍收到错误。

根因：开启 `@view-transition { navigation: auto; }` 后，跨文档过渡可能被快速导航、目标页面尚未 opt-in 或减少动态效果设置中止；`PageSwapEvent`、`PageRevealEvent` 提供的 ViewTransition Promise 会拒绝。

解决：在共享 `motion.js` 的 `pageswap` 与 `pagereveal` 监听中，对 `event.viewTransition` 的 `ready`、`finished`、`updateCallbackDone` 分别处理拒绝；减少动态效果的 CSS 中禁用跨文档过渡。仅消费过渡对象的拒绝，不拦截全局错误。

验证：2026-10-18 正式 Web 资源下，Edge 手机导航从首页进入克隆中心通过；图片作品跳转继续编辑、返回首页及共享动效 4 项浏览器回归通过，无 `pageerror`。
