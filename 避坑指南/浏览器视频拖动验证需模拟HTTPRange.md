# 浏览器视频拖动验证需模拟 HTTP Range

表现：实际 MP4 能加载和播放，但自动化测试修改播放进度后始终回到 0，`video.seekable` 只有 `[0, 0]`，导致误判播放器拖动功能损坏。

根因：浏览器测试拦截媒体请求时忽略 `Range`，对所有请求一律返回 200 和完整文件；媒体服务行为不完整，浏览器没有建立可跳转的媒体区间。

解决：测试媒体路由读取 `Range: bytes=start-end`，返回对应字节片段、206 状态、`Accept-Ranges: bytes` 及正确 `Content-Range`。无范围请求才返回完整文件。用真实 MP4 验证元数据、播放时间、跳转和清理，避免仅检查进度条数值。

验证：`tests/test_cloud_account_admin_browser.py` 对现有 `tests/fixtures/mock-upstream-video.mp4` 使用范围响应，暂停后跳转至 50% 并核对 `currentTime`，同时验证音量、静音、倍速、全屏、缩放复位和翻页释放。此修复只完善测试媒体服务，未改变生产播放代码。
