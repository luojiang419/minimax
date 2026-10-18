# 克隆 iframe 远程 HTTP 图片导入需兼容 UUID

表现：本机 localhost 正常，其他电脑通过普通 HTTP 访问，视频可上传，参考图片选完仍为 0 张；控制台报 `crypto.randomUUID is not a function`。

根因：`randomUUID()` 仅在安全上下文提供，localhost HTTP 被视为可信来源，普通 HTTP 主机名/IP 则不提供。参考图导入在上传之前先创建 UUID，因此直接抛错。主页面即便已打兼容补丁，iframe 有独立全局对象，无法继承。

解决：在克隆 iframe 的模块入口初始化缺失的 `crypto.randomUUID`，使用 `crypto.getRandomValues()` 生成 UUID v4，保留可用的原生方法。这样素材 key、历史恢复、云端消息 nonce 及生成服务检查共享兼容逻辑。同步桌面副本并更新脚本缓存标记。

验证：`tests/test_clone_http_upload_browser.py` 用 Edge 的 DNS 映射访问非 localhost HTTP 测试主机，确认真实 `isSecureContext=false`，不手动删除原生方法模拟环境；验证视频后添加图片、同名图片 key 唯一、引用重排和云端服务检查/提交。同时覆盖 localhost 原生路径。修改前复现精确异常，修复后两种来源均通过。验收详情见 `开发任务/166-克隆中心远程HTTP参考图片上传修复.md`。
