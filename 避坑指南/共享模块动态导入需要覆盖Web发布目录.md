# 共享模块动态导入需要覆盖 Web 发布目录

表现：桌面与隔离预览能正常使用镜头检测，正式 Web 工作台却可能在点击探测时请求不存在的 `/assets/studio/clone-center/vendor/mediabunny.js`。

根因：同一模块会发布到根路径和 `/assets/studio/`，而完整克隆素材模块位于 `/assets/clone-center/`。直接用固定的 `./clone-center/vendor/...` 相对路径，不能同时覆盖这两种目录关系。页面初始化时动态模块尚未加载，普通启动检查也发现不了。

解决：`shotDecoderUrl()` 按当前模块 URL 解析实际媒体依赖位置；桌面/根模块使用同级 `clone-center/`，Web studio 模块使用上一级 `clone-center/`。所有副本仍从桌面源码标准同步，不额外维护手写 Web 版本。

验证：Node 比较桌面、根路径和正式 Web 的 URL；FastAPI 实测对应模块与 vendor 路由均返回 200；真实浏览器同时验证 File 解码与源片 URL 按需读取，确认没有上传或生成请求。相关用例在 `tests/test_shot_detection.mjs`、`tests/test_shot_detection_browser.py`、`tests/test_clone_static_routes_browser.py`。
