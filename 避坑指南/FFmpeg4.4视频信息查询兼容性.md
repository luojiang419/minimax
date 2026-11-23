# FFmpeg 4.4 视频信息查询兼容性

表现：算力节点参考图片上传正常，视频上传 HTTP 400，生成按钮一直等待视频上传。旧界面只短暂显示错误；不能把浏览器成功预览本地视频当作后端上传成功。

根因：Ubuntu 22.04 的 FFmpeg 4.4.2 不识别 `-show_entries` 中的 `stream_side_data=rotation`。同一个正常 MP4 在新版 Windows FFmpeg 可读取，在该节点返回 `No match for section 'stream_side_data'`，即使视频本身没有旋转元数据也会失败。

解决：使用 `ffprobe -v error -select_streams v:0 -show_streams -show_format -of json video.mp4`，从完整流信息读取尺寸、帧率、`tags.rotate` 和 `side_data_list.rotation`，从容器信息读取时长。无需升级用户系统 FFmpeg，也不能丢掉旋转信息，否则竖屏视频尺寸会反转。探测失败应显示有界 stderr，超时单独提示；客户端保留上传错误并支持重试。

验证：2026-10-18 在真实 AutoDL 节点 `/usr/bin/ffprobe` 4.4.2 上，同一 960×506、24 FPS、15.167 秒 MP4 的旧查询返回 1，新查询返回 0；部署后真实界面视频和图片均上传成功、生成按钮启用。兼容旧查询能力、旋转元数据、错误和超时的回归及节点浏览器共 57 项、35 个子测试通过。

真实生成补验：修复后的节点通过工作台界面成功完成 4 秒、20 步、608×352 的克隆，输出 24 FPS、96 帧 H.264/AAC 视频；已检查六个时间点的画面。修复随工作台 0.4.138 发布，节点端仅替换媒体探测函数并重启 Web API。
