# 305-MiniMax参考图自动缩放与工作流说明精简

[CODEX_LONG_TASK_CONTINUE_V3]

当前状态：全部完成，0.4.177已通过标准发布与魔塔匿名完整回下载验收；本机运行中的安装版保留。
下一步：用户可在工作台检查更新至0.4.177；本任务无待办。
TODO：无。
最近验证：源码112 passed、浏览器12 passed；实际包内后端211 passed、超分18 passed；567项载荷、224项Web哈希、24组累计能力及原生版本通过；包内真实网页错误0；公开完整回下载SHA、普通/去缓存latest及Range206通过。
Git：主目录fix/minimax-reference-resize-picker-help-20261117；公开累计分支release/workbench-0.4.177-minimax-reference，构建源码5e1efa0a，修复来源09ae70cb。今日GitHub检查已完成，仅本地提交，不push。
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


## 0.4.177魔塔公开发布完成

- 用户授权发布后，从最新公开0.4.176累计源61cace21合入09ae70cb；整文件换行冲突按发布版逐处应用修复，保留旧23组累计能力并新增MiniMax大参考图与点击问号说明的门禁，共24组。参考图路由AST检查兼容先解析values数量再解码；未删除既有路由校验。
- 初次测试在AST检查更新前加载了旧模块，造成25项发布合同回归失败；更新检查后同一组合重新运行112 passed。包内UI首轮误用独立/image-studio/入口，模块相对路径404；改用产品实际“图片创作”Tab的/assets/image-studio/index.html嵌入页后，完整UI回归通过，浏览器错误0。上述验收修正不绕过产品检查。
- 标准build_workbench.ps1完成原生release编译（2分13秒，6条原有未使用函数警告），随后innounp完整性检查、实际解包和逐文件比对通过。七类依赖清单与0.4.176逐字节相同，不上传重复依赖、不夹带模型、Python或ComfyUI完整运行时。
- 本轮所有后端回归从实际解包app模块导入，211 passed；超分18 passed；源码112 passed与真实Edge浏览器12 passed。包内实际API/网页通过模式、步数、作者教程、单一标准视频入口、8组播放命中区、固定进度、分段提交、源视频I/O、时长/音轨规则及图片/视频菜单无tooltip与问号教程。完整GPU出图未在本轮重复执行。
- 发布期间发现主目录7个文件回退为修复前已提交内容，已逐文件确认与21e79679相同后恢复09ae70cb实现；保留同时出现的0.4.176安装版Web版本元数据改动，未将它们混入本次Git提交。隔离累计源及验收安装器不受影响，恢复后主目录224项Web哈希通过，证据workspace-source-restoration.json。
- 发布分支 `release/workbench-0.4.177-minimax-reference`，构建源码 `5e1efa0aefe832e273bb34ddecb76456a8fc4f9f`；安装器34,354,673字节，SHA256 `e0a827f41135abbc054c337d617c4f2a284621f17d4dc00f1bbf9bfe30b6df6c`；包内EXE SHA256 `2b715da3cd1a8aefddd17e06d7be7b61950194cbcbb4dc27c4b1ffee5575fd61`，FileVersion/ProductVersion均0.4.177.0。567项应用载荷、224项Web manifest及24组累计能力检查通过。
- 标准publish_modelscope_update.ps1先公开校验全部依赖与模型，再上传版本安装器、完整回下载校验，最后更新updates/latest.json。独立匿名验证时间2026-11-17T13:37:19.173679+08:00，普通与去缓存latest一致、完整安装包大小/SHA一致、Range bytes=0-63返回206及bytes 0-63/34354673。
- 公开下载：https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.177/MiniMax-H3-Workbench-Setup-0.4.177.exe 。证据outputs/release305，状态文件同步主目录及发布分支。本轮不替换本机EXE、不重启用户工作台和生成服务；用户输入输出及未跟踪备份保留。
