# Windows 作品目录缓存不能只比较时间戳

表现：作品目录连续新增、删除文件时，缓存测试偶发保留已删除的视频；单纯比较目录 `modified` 时间未能发现第二次变化。

根因：Windows 文件系统可能合并短时间内的目录时间戳更新。目录时间戳相同不代表目录内容未变化。

解决：Python 与 Rust 作品索引通过 `FindFirstChangeNotificationW` 订阅文件名、大小及最后写入变化，请求时用 `WaitForSingleObject(handle, 0)` 非阻塞读取信号，再用 `FindNextChangeNotification` 重新布防。监听先于扫描建立，扫描期间变化会保留到下次请求。缓存淘汰关闭句柄；保留目录时间戳与 30 秒过期兜底，手动刷新及生成/删除路径可主动失效。监听只用于缓存判断，不额外启动轮询线程。

验证：`tests/test_video_library.py` 覆盖分页、计数复用一次扫描，外部新增删除与原地改写；Rust `video_index::tests::cache_reuses_snapshot_and_detects_external_changes` 覆盖相邻请求直接新增删除，不插入延时。2026-10-17 均通过。2295 个真实作品的连续 21 次分页/排序只扫描一次，首次约 14ms，缓存页平均约 0.45ms；该数据仅衡量目录索引与分页，不包含网络、数据库及缩略图加载。
