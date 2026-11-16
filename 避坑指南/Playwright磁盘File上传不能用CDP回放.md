# Playwright 磁盘 File 上传应走真实 HTTP

表现：`set_input_files` 选择本地 MP4，拦截请求并把 `request.post_data_buffer` 原样交给 TestClient 后，FFprobe 报 `moov atom not found`；前端没有读取错误。同样方法对浏览器编码后生成的 Blob 可能通过。

根因：CDP 获取磁盘 File 的 multipart postData 时可能省略文件内容。拦截数据不等于浏览器实际发送的完整请求，不能据此判定视频或上传实现损坏。

解决：让该上传请求 `route.continue_()` 直接到隔离 HTTP 服务，服务器读取真实请求体，再转发给 TestClient 或受控 API。注意跳过已有通配 mock，避免收到 JSON 占位响应并将它当成视频。网络服务仅连接测试临时目录，不连接用户生成后端。

验证：`tests/test_video_source_trim_browser.py` 的 `http-service` 路径实际上传 8 秒 MP4，服务裁切 1.25–3.75 秒后上传生成快照。FFprobe 验证 2.5 秒且音画齐全，首帧比对确认非零入点；桌面/Web 两组均通过。见开发任务 303。
