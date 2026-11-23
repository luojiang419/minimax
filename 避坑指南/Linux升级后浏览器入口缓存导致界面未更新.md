# Linux升级后浏览器入口缓存导致界面未更新

表现：服务器版本及代码校验已更新，但网页自动重连后仍显示旧版更新策略，缺少新弹窗；web与public-web的模块哈希均正确。

根因：HTML中的desktop-bridge.js一直使用相同缓存键，浏览器复用了旧入口；旧入口继续导入没有版本键的server-updates.js，仅修改内部导入语句不足以让已缓存的入口重新执行新代码。

解决：scripts/build_linux_update.py每次构建按Linux发行版本替换HTML内JS/CSS入口查询参数，记录最终字节哈希；desktop-bridge.js按bootstrap返回的运行版本导入server-updates.js。Windows入口及发布通道保持原规则，不覆盖已经发布的Linux不可变版本包。

验证：实际0.1.2自动发现0.1.3，显示新弹窗，选择暂缓后刷新不安装；手动重开并确认后自动重连，HTML入口变为/assets/desktop-bridge.js?v=linux-0.1.3，无需再次手动清缓存。服务器完整文件哈希及私有配置、历史图片保持一致。证据见开发任务/180-Linux服务器魔塔独立自动更新.md。
