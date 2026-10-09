# WebView 本地配置不能直接视为后端共享配置

## 表现

工作台“AI 助手”已保存 API，但独立浏览器打开的 7860 网页仍使用本地 Qwen。两边界面都在同一项目中，容易误以为配置天然共享。

## 根因

工作台配置原先只保存在 Tauri WebView 的 localStorage，作用域属于 `tauri.localhost` 和 WebView 用户目录；Python Web 后端与普通浏览器既不能通过同源 API 读取，也不应解析正在使用的 LevelDB 文件。API Key 又是 Windows DPAPI 密文，不能降级成明文文件解决。

## 解决方法

- 工作台保存、删除和启动恢复服务商列表时，调用 Tauri 命令同步一份经过字段白名单清洗的共享 JSON。
- 共享文件只保存 DPAPI 密文，不接受 `apiKey` 明文字段，并加入 `.gitignore`。
- Python 后端由当前 Windows 账户调用 `CryptUnprotectData` 解密，按列表顺序调用启用的服务商。
- 存在启用服务商时，即使全部失败也不能静默改用 Qwen；只有列表为空时才允许本地 Qwen。
- 返回 `optimizer.source/name/model` 给前端，页面明确显示实际使用路径，避免“看起来像调用了 API”的歧义。

## 验证

旧 localStorage 中的 A01 在新版工作台启动时自动迁移；共享文件无明文 Key。真实网页版 HTTP 请求返回 `source=assistant`、A01、`deepseek-flash`，请求前后均没有 Qwen 进程。
