# 缩略图转码与作品删除的 Windows 文件占用冲突

## 表现与根因

作品列表批量加载缩略图时删除视频，出现 `PermissionError: [WinError 32]`。完整浏览器回归在删除 `clip_047.mp4` 时复现：FFmpeg 正在读原视频，Windows 不允许同时 unlink。

## 解决

`app/media_access.py` 为同一视频协调转码和删除，最后一个使用者离开后回收锁。等待转码时不持有作品库全局锁，其他作品的读取与保存可以继续。删除成功后重新读取作品清单再更新，避免丢掉并发新增记录。外部播放器或权限导致的占用返回 HTTP 409 和明确提示，保留作品记录。

前端释放缩略图时同步取消加载并归还并发槽，防止翻页后旧请求占满队列。

## 验证

`tests/test_workbench_performance.py::WorkbenchPaginationTests.test_delete_waits_for_thumbnail_without_blocking_library_reads` 检查转码与删除互斥以及列表读取不被阻塞；`tests/test_workbench_browser.py` 使用真实 FFmpeg、251 个隔离视频，完整删除和尾页回退通过。

## 删除弹出 Failed to fetch

工作台停服后仍可通过 Tauri 读取本机作品。从作品卡片、详情或任务菜单删除时，必须按作品来源处理。本机离线视频通过原生命令清理文件和作品索引，在线作品使用所属服务，节点归档只删除本机副本。桌面跨域预检由桌面中间件处理，集群的节点间媒体跨域规则继续使用原有限制。

原生与 Python 通过 `outputs/works.lock` 串行更新 `works.json`。文件无法删除时保留作品记录。图片文件删除与两处数据库记录更新使用同一个 SQLite 写事务，文件占用时回滚。HTTP 断线时提示先刷新确认结果，避免对同一操作自动重发。
