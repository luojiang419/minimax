# HTTP反代页面的队列锁与视频裁切兼容

表现：localhost正常，公网HTTP提示“不支持后台任务锁”；修复队列锁后，克隆上传又提示需要HTTPS才能本地裁切。

根因：浏览器将localhost视为安全上下文，但普通公网HTTP不是。Web Locks、crypto.randomUUID、WebCodecs等接口因此有差异，不能把接口缺失一律归因于浏览器版本过旧。iframe也有独立全局对象，不能假定继承主页面的UUID兼容实现。

解决：原生Web Locks可用时继续使用；否则在已有IndexedDB的readwrite事务中实现租约及任务写入时的所有者核验，支持刷新释放、过期接管、File快照和提交不确定状态保护。不得直接去掉锁或只靠localStorage读写争锁，避免多窗口重复生成。pagehide异步删除可能来不及提交，需要可同步记录的释放提示，但抢占仍以IDB原子事务为准。

克隆在HTTP无WebCodecs时上传原视频并保留选区，使用已有服务端裁切；HTTPS/localhost继续浏览器裁切后上传片段。反代验证必须使用非安全来源，检查API/素材/结果仍指向同一反代地址，不能用localhost冒充公网验收。

验证：真实HTTP与localhost、多标签页、准备阶段和提交阶段的过期接管、刷新及存储失败均有回归；另覆盖HTTP图片排队及克隆真实文件上传。公网实际验收见 `开发任务/254-公网HTTP后台任务锁兼容修复.md`。Chromium可能不通过CDP返回文件上传的multipart body，应以服务端保存的素材和提交响应确认上传，不能误判并重复生成。

2026-11-01 复发：桌面源码已经包含修复，但服务实际使用的 `web/studio/submission-queue.js` 及三个 Web 副本仍是旧代码；仅测试 `desktop-workbench/src` 会全部通过，公网仍失败。HTTP 行为回归必须同时服务桌面源码和真实 `web` 目录，并核对公网资源 SHA 与四个队列副本的清单哈希。若全量同步还涉及历史版本差异，先检查 diff，避免把当前 Web 版本、下载等既有修复回退；本次只补齐四个队列和克隆 HTTP 裁切分支，更新对应清单。根路径队列也固定 LF，防止 Windows 检出改变已核验哈希。
