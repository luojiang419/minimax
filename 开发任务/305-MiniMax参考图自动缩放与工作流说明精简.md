# 305-MiniMax参考图自动缩放与工作流说明精简

[CODEX_LONG_TASK_CONTINUE_V3]

当前状态：用户已授权发布魔塔；以最新公开0.4.176累计源准备0.4.177。
下一步：累计合入、标准构建、实际安装器解包回归、标准发布及匿名回下载验收。
TODO：完成0.4.177发布与状态记录；本机运行中的安装版和用户任务保留。
最近验证：后端首轮55 passed，补充超宽图后MiniMax专项12 passed；真实Edge页面12 passed；224项Web manifest哈希及工作流源同步通过，图片与视频菜单截图已检查。
Git：fix/minimax-reference-resize-picker-help-20261117；起点21e79679；本任务文件独立本地提交，今日GitHub检查已完成，不push。
阻塞：无。

## 验收要求

- 根据实际解析出的图片工作流，MiniMax大参考图先等比缩小再解码输出，不裁切、不覆盖原文件；遵循原生参考管线2048短边上限，保留小图与原生后端的对齐处理。
- JSON与OpenAI文件上传均经过相同模型解析与处理；保留上传字节限制、损坏图片拒绝及其他模型的既有行为。
- 图片与视频工作流列表和当前选项不再悬浮显示简介，点击问号仍可查阅教程，键盘选择正常。
- 用户最新要求“发布到魔塔”覆盖前轮仅源码交付的阶段限制；正式版本0.4.177，运行中的用户任务和输入输出保留。

## 0.4.177累计发布准备

- 已读取发布状态及任务304，匿名latest确认0.4.176，0.4.177目标安装器404。发布基线 `release/workbench-0.4.176-video-memory` / `61cace21`，其构建源码511a7983；本轮修复来源09ae70cb。
- 复用干净隔离工作树 `.tmp/local303-source`，新建 `release/workbench-0.4.177-minimax-reference`；核对最近独立分支，上一轮完成的内存保护等已全部累计，无其他已完成新功能需合入。保留全部旧23组检查并追加本轮防回退门禁。
- 合入时图片服务因历史CRLF/LF差异产生整文件冲突，基于发布版服务逐处应用本轮9行修改，保留发布版MiniMax自动准备及所有既有行为，不用开发快照整文件覆盖。

## 实现与实际验证

- `app/image_studio.py` 先按参考图数量解析实际工作流，再解码；避免请求默认model为Qwen但实际选择MiniMax时使用错误的限制。文件上传保留原始字节交给同一入口处理，消除提前解码拒绝与重复PNG转换。
- `app/qwen_workflow.py` 允许显式传入短边上限；MiniMax使用 `app/minimax_image_workflow.py` 定义的2048短边，与原生节点的IMAGE_REF_VAE_MAX_SHORT_EDGE一致。提前执行EXIF方向修正、仅向下的Lanczos等比缩放，超宽图同时受1600万像素预算约束；后端继续按原生规则完成32像素对齐和视觉编码。其他模型保留既有限制，不改目标输出尺寸、原文件或参考图次序。
- `desktop-workbench/src/workflow-picker.js/.css` 删除tooltip节点、定位、悬停/聚焦监听及当前选项按钮的title介绍，菜单提示改为“点击 ? 看教程”；保留问号教程、案例、键盘选择、Esc关闭及工作流持久化。同样更新Web根目录和studio副本及manifest的四个对应哈希。
- 通用前端同步器会将历史上未完全同步的其他Web模块一并改写；已撤销本轮产生的无关同步，并按原manifest哈希恢复63项原始换行字节，最终224项全部哈希一致。未将其他模块变化带入本次提交。
- `.venv/Scripts/python.exe -m pytest tests/test_minimax_image.py tests/test_image_studio.py tests/test_qwen_api_compat.py -q`：55 passed；添加10000×2000超宽边界后再运行MiniMax专项：12 passed。覆盖6000×4000、4000×6000、4096正方形、全景、小图、EXIF、损坏图片、字节限制、JSON与OpenAI文件上传入口。6000×4000实际转为3072×2048，红蓝边缘保留，任务参考文件与传入执行器字节一致。
- `.venv/Scripts/python.exe -m pytest tests/test_workflow_picker_browser.py -q`：12 passed，新增菜单截图后再次12 passed。真实Edge加载桌面与Web页面，悬停/聚焦无tooltip、问号教程/外链/案例可用、工作流切换与保存提交、键盘与窄屏通过，脚本错误0。截图 `.tmp/workflow-picker-validation/desktop-image-menu.png`、`web-image-menu.png`、`video-menu.png` 已抽查。
- 本轮没有调用GPU做完整出图、重启用户服务、替换EXE或发布安装器；验证范围是素材处理、任务入队及真实页面交互，不把隔离执行器当成真实模型推理。
