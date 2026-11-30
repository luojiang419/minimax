# Lite 片场独立入口避免资源回退

- 表现：新编译片场脚本内的服务端渲染入口，在请求 `/ai-set/index.html` 后消失，浏览器等待入口超时。
- 根因：正式片场属于固定魔塔依赖快照，`creative_resources` 会校验并补齐规范文件。直接改写该快照的 `workbench.js` 会触发旧资源恢复，覆盖新脚本。
- 处理：保留原快照和校验逻辑。Lite 从相同片场源码单独构建 `lite-workbench.js`；客户端使用独立入口，服务器渲染使用 `/api/lan/client/scene-page`，共享现有 Three.js、QuickJS 资源。新增资产随应用 Web 代码交付。
- 验证：真实服务器 Edge 无头浏览器完成 PNG 分镜、H.264 白模视频和 QuickJS 脚本执行，原魔塔版本目录及依赖清单未覆盖。
