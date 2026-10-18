# 优云 H3 审核 blocked 终态与素材容量预算

表现：上游明确审核拒绝，但本地或账号后台仍 running/cancel_requested，计时持续增长且没有错误原文。

根因：优云实际查询返回 `status=blocked`，虽然公开文档仅列 failed/cancelled；旧状态机把未知状态当作 running。worker 先取消再查询，取消异常也会跳过终态查询；只读 error.message 会丢失字符串错误。

解决：明确将 blocked 等拒绝/终止态规范为 failed，保留错误原文；取消失败继续查询，不能仅凭网络异常认定生成失败。账户 worker 使用原有行锁与幂等释放流水，拒绝迟到响应覆盖终态。客户端停止失败计时，在主窗口中央以 textContent 展示完整原因，支持复制并防重复通知；克隆 iframe 通过父页展示。

容量核对：2026-10-18 官方 `https://www.compshare.cn/docs/minimax-h3/api/minimax-h3-video-api` 规定图片 30 MiB、视频 50 MiB、音频 15 MiB，Data URL 总请求体 72 MiB。平台视频预处理为 H.264/24 FPS/短边最多 720。12 MiB 是旧客户端自加限制。

编码：合规且总请求未超限时保留原文件。超限按 Base64 4/3 膨胀和整次请求剩余容量分配预算；先 CRF 17/slow，必要时按时长与音频开销计算双遍码率并实测文件大小，避免固定 4M/2M/1M 造成不必要损失。不要复用旧低质量缓存。PNG 重编码保留透明度。

验证：实际任务查询确认 blocked；生产任务恢复 failed、只释放一次 180 积分且扣费 0。两种云端模式浏览器验证居中原文、复制、停止计时和去重；真实 Rust/FFmpeg 与 Python 验证强制容量预算，独立数据库验证取消异常后继续查询和幂等释放。详细证据见开发任务 166。
