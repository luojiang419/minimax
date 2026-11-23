# 云端工作台生成资源被 vendor 忽略规则漏提交

表现：本机同步检查、服务器哈希检查均通过，但用 Git 暂存对象核对云端 manifest 时，提示 clone-center/vendor/LICENSE 不在索引；全新检出后会缺裁切库并导致启动校验失败。

根因：仓库通用 vendor/ 忽略规则同时匹配云端静态导出目录，git add 父目录不会包含 mediabunny.js 及许可证。服务器从工作目录直接打包，因而掩盖了仓库交付不完整的问题。

解决：仅为 cloud_service/browser_web/clone-center/vendor 下的 mediabunny.js、LICENSE 和 README.md 增加精确白名单，不放开整个运行时 vendor 目录。静态导出保持 LF，发布前逐项读取 Git 暂存对象并计算 SHA-256，与 manifest 中的全部条目核对。

验证：2026-10-25 本轮 90 项云端静态资源的 Git 暂存对象全部存在且哈希一致；服务器 103 个完整发布文件也与本地发布收据一致。未将推理运行时、模型或密钥作为静态资源提交。
