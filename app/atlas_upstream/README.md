# 重构视界局部编辑移植

来源为 `luojiang419/SHIYIN-AI` 的实际运行版本（2026-11-26 快照）。原始文件路径和 SHA-256 见 `UPSTREAM.json`，许可见 `LICENSE-SHIYIN-AI`。

前端完整模块位于 `desktop-workbench/src/image-studio/atlas/`，同步副本位于 `web/image-studio/atlas/`。包含原版标定画布、蒙版编辑、图层、生成版本、历史、快捷键和文本编辑器。工作台原入口通过 `local-edit.js` 打开独立 iframe；`minimax-host.*` 和 `minimax-bootstrap.js` 只负责宿主地址、缓存隔离、返回保存、结果回传以及窄屏面板适配。

后端保留原版文档、草稿、蒙版、候选、图层合成和历史协议。`app/atlas_workbench.py` 将路由放在 `/api/image-studio/atlas`，使用现有图片浏览器会话；工程、引用及产物按用户隔离保存在图片目录的 `atlas/` 下。源码中的后台任务沿用 `copy_context`，保证后台推理和合成也使用提交者的目录。

图片生成调用现有 `ImageStudio.create` 和 GPU 队列，助手沿用工作台共享配置。内部生成裁片保留记录，但不显示在主任务栏与作品库；最终合成结果自动保存为普通图片作品，重新打开结果可回到原编辑工程。MiniMax Image 使用已验证的粉色轮廓定位图，避免将原版黑白蒙版重绘进结果。

SAM 使用原版固定 revision 首用补齐并缓存，交互蒙版使用 CPU，避免占用 H3 与图片生成的显存。Python 依赖优先复用工作台运行环境和既有依赖补齐程序，不内置模型或完整运行时。工程与输入输出默认永久保留，不执行原宿主的自动过期回收。

原有局部编辑 API 继续保留。发布检查保留旧实现的检查，并增加原版移动、角点缩放、聚焦和 Delete 删除的等价实现检查，禁止只复制入口或遗失配套模块。

验证入口：

```powershell
python -m pytest tests/test_atlas_workbench.py tests/test_image_local_edit_browser.py tests/test_image_local_edit.py tests/test_image_studio.py -q
```

浏览器验收使用真实 HTTP、原版前端和持久化接口；生成结果采用确定性模拟推理，检查最终像素、作品保存和用户隔离。实际 SAM CPU 加载单独验证。正式打包仍须通过项目的累计能力、H3 依赖及实际包内回归检查。
