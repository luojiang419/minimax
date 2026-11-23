[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen 图片创作与 H3 视频全链路演示

状态：参考图上传入口固定在最后一行最右侧，移除空格子占位；画幅与分辨率联动功能保持正常。
下一步：刷新已打开的图片创作页即可使用。
TODO：本轮无未完成项。
最近验证：本轮 9 项浏览器回归、4 项拖放检查及 16 组独立/桌面内嵌素材数量组合通过，添加、删除、清空与文件选择器正常；Web/桌面副本一致，语法及 diff 检查通过。
追加验证：2026-10-16 原 vendor/ComfyUI 0.33.4 + H3 Python（PyTorch 2.11.0+cu128）的实际 API 提交与逐组件 CPU 加载测试完成，结果见文末。
Branch/Commit：`fix/image-reference-add-last` / `HEAD`（本轮实现与验收记录同一提交）；起点 `4f5b4b0`。
GitHub：2026-10-17 已检查；当前 feature branch 未配置上游，本阶段仅本地交付，不推送或发布应用。
阻塞：无。轻量升级包继续排除模型和大型依赖，魔塔资源已具备；未构建/发布应用安装包，也未更新应用 `latest.json`。

## 参考图添加入口与空态（2026-10-17）

- 后续发布：本轮调整已随工作台 0.4.130 发布魔塔，详见 `158-工作台0.4.130魔塔发布.md`；下文为功能验收阶段记录。
- 删除 `renderReferences()` 为凑满三格创建的空占位按钮，未添加图片时只保留一个“＋ 添加图片”入口。
- 添加入口保持为图片列表最后一个元素，并通过 `grid-column: -2 / -1` 放到最后一行最右侧；图片仍按上传顺序排列，添加、逐张删除和清空后重新计算行数。沿用 16 张容量上限，满额后隐藏入口，删除一张后恢复。
- 多行格子变矮时显示完整加号并自动收起辅助文字，避免添加入口文字被裁切；空态保留加号及“添加图片”。
- 修改 `web/image-studio/app.js`、`styles.css`、`index.html` 的渲染、样式和缓存标记，并通过既定同步脚本更新桌面副本。
- 既有编辑回填、尺寸控件布局、清空与迟到读取浏览器回归 9 passed；`tests/test_image_studio_reference_drop.mjs` 为 4 passed。独立 Web 与真实桌面静态副本的内嵌页各检查 0/1/2/3/6/12/15/16 张图片，16 组均无占位，入口在末尾且右对齐，删除、清空和文件选择器可用，无脚本错误。证据 `.tmp/image-reference-add-last/checks.json` 及同目录截图。
- 本轮未提交 GPU 任务、不递增正式版本、不构建或发布安装包；在线图片页刷新即可加载。

## 图片画幅与分辨率拆分（2026-10-17）

- 后续发布：本轮调整已随工作台 0.4.129 发布魔塔，详见 `157-工作台0.4.129魔塔发布.md`；下文记录功能验收阶段状态。
- 将原“画幅与尺寸”替换为同行的“画幅”和“分辨率”下拉框，切换画幅保留分辨率档位；分辨率选项直接展示输出像素。
- 常用比例：1:1、4:3、3:4、3:2、2:3、16:9、9:16、21:9、9:21、2:1、1:2、4:1、1:4、5:4、4:5、16:10、10:16。每种支持 512 预览、1K、2K、4K 档位，按像素预算计算并限制最长边 4096，输出保持精确比例；4K 继续使用已有后端放大流程。
- “自定义”提供整数宽高，范围 64～4096、比例 1:4～4:1，与 `app/qwen_workflow.py::parse_size` 一致，覆盖所有其余合法比例和分辨率。采样网格对齐与约 2K 原生预算仍由现有后端处理。
- 隐藏的 `size` 保留既有 API 格式；旧草稿、官方推荐尺寸和历史任务回填均保留精确宽高，未强制转换到新预设。新增分辨率档位保存，4:1 等不同档位输出相同时刷新仍恢复原档位。
- 实现位于 `web/image-studio/{index.html,styles.css,app.js,size-selectors.js}`，通过既定同步脚本更新桌面副本。新尺寸回归位于 `tests/test_image_studio_size_browser.py`，清空输入回归改用新画幅控件。
- 验证命令：`.venv/Scripts/python.exe -m pytest tests/test_image_studio.py tests/test_workbench_frontend_bundle.py tests/test_image_studio_edit_browser.py tests/test_image_studio_size_browser.py tests/test_clear_creation_inputs_browser.py::test_image_clear_preserves_jobs_parameters_and_clears_saved_prompt -q`，33 passed；JS 语法、diff 检查及 Web/桌面副本一致性检查通过。
- 独立 Web 和桌面内嵌副本遍历 17×4 组合，均可被真实后端尺寸解析器接受、输出比例精确、原生采样预算合法；验证请求尺寸、旧任务恢复、自定义超界拦截、刷新保留档位。1280×720、874×892、560×720 检查无横向溢出，桌面窗口生成按钮与参数可见。截图 `.tmp/image-size-selectors/`。
- 7860 正式 API 页面、7872 预览实际加载并切换至 16:9 / 2K，读回 2720×1530，模型已就绪且无脚本错误；证据 `live-check.json`、`live-7860.png`、`live-7872.png`。本轮未提交实际 GPU 任务，不重建 EXE、不递增版本、不发布更新；在线图片资源刷新即生效。

## 图片与视频创作导航调整（2026-10-17）

- 底部导航交换图片与视频入口，顺序为“概览、图片创作、视频创作、克隆中心、作品管理、设置”；原“工作台”导航文案改为“视频创作”，图片页右上角链接同步更名。
- 保留内部 data-target 与页面路由，实际切换两种创作页均正常，视频描述和生成参数保留；不变更 API 或生成逻辑。
- `pytest tests/test_workbench_frontend_bundle.py -q`：3 passed；界面证据 `.tmp/image-video-nav/video.png`、`image.png`。
- 桌面 release 构建通过（1m48s），根目录 EXE 已更新并重启，与构建产物 SHA-256 一致（`64884754848f0aced75f0c3ee131c4bc30e894241e08f16f1aef7d0735d9161f`）；构建日志 `.tmp/image-video-nav-build.log`。API 和 ComfyUI 未停止，本轮不递增版本或发布更新。

## 左侧面板与尺寸下拉框合并（2026-10-17）

- 移除独立画幅按钮，将所有现有分辨率、画幅说明合并到一个“画幅与尺寸”下拉框；保留 size 值与草稿格式，不改生成 API。
- 采样步数、图片数量、Seed 同行显示，Seed 不再藏于“更多参数”。取消参数区内部滚动，参考格子按面板剩余高度、图片数量动态排成 3/4/6 列；描述框仍位于生成按钮正上方；较高窗口将多余空间分给描述框，避免上传格子被拉得过长。
- 默认 874×892 下参数区 clientHeight/scrollHeight 均为 338；1280×720 下均为 325，面板均为 564。通过真实文件选择器添加 16 张参考图后全部显示，尺寸、Seed 和按钮仍位于面板内，未用隐藏溢出掩盖参数。
- 实际切换横屏下拉项，读回 size 为 1344x768；已恢复原 1024x1024、原描述和空参考图状态，临时窗口尺寸已恢复。
- 15 个 Python 图片接口/前端用例、JS 语法及 diff 检查通过。界面资源由正式 API 动态提供，本轮不需要重建桌面 EXE；当前 7872 预览已刷新，其他已打开的图片页刷新即可加载。
- 截图：`.tmp/image-studio-compact-settings/final.png`、`full-16-1280x720.png`。未提交 GPU 任务、未发布更新。

## 视频参考图入口调整（2026-10-17）

- 图片预览下按钮及空态文案统一为“用作视频参考图”，任务完成卡片改为通用的视频创作提示。
- 桌面消息交接与独立 Web 的 `?image_id=` 交接同步切换到多参考素材，并追加所选图片；不替换首帧，不清空原素材，不改原视频描述。沿用 9 张图片上限，满额时明确提示。
- 7872 实际 UI 连续带入两张生成图片，显示 P1、P2 和图片 2/9，原橘猫视频描述保留；7860 独立 Web 带入一张图片，显示多参考素材和成功提示。未再次提交 GPU 生成任务。
- 验证：`node --test tests/test_workbench_assets.mjs tests/test_workbench_references.mjs` 为 6 passed；`pytest tests/test_workbench_frontend_bundle.py tests/test_image_studio.py -q` 为 15 passed；三个受影响 JS 的语法检查通过。桌面 `npm run build -- --no-bundle` 成功，日志 `.tmp/image-video-reference-build.log`。
- 根目录桌面 EXE 已替换并正常重启，与构建产物 SHA-256 一致（`1bbb0665f9ee072bb482c3d23ee1a6477b8ac8a3c191756f289447467565eb88`）；旧程序保存至 `backup/v051-qwen21-backport/MiniMax-H3-Workbench-before-video-reference.exe`，API 与 ComfyUI 未停止。实际界面截图 `.tmp/image-video-reference/image-button.png`、`video-references.png`；当前用户预览停留于图片页。

## 描述编辑框位置调整（2026-10-17）

- 将 `#prompt` 及字数标签从滚动参数区移到 `.composer-bottom`，紧邻生成按钮上方，间距 10px；描述与按钮固定可见，上方参考图和参数独立滚动。
- 限制编辑框的可调整高度，避免压住生成按钮；保留原控件 ID、必填校验和草稿恢复。
- 当前 7872 预览已刷新，恢复原有两张参考图，提示词及参数保持原样。实测编辑框底部 702.5、按钮顶部 712.5；截图 `.tmp/image-studio-prompt-footer/preview.png`。

## 常驻参考图格子与统一输入（2026-10-17）

- 移除“文生图 / 参考图编辑”切换和前端模式状态，旧草稿仍恢复原提示词/参数，不再依赖旧 mode。提交时直接收集当前参考图数组；空数组即文字生成。
- 参考区始终显示计数与格子，点击“添加图片”或空格子可多选，添加后显示编号、缩略图和逐张移除；支持一键清空，最多 16 张，每张 20MB，PNG/JPG/WebP。
- 页面内接收外部图片文件拖入，显示上传区高亮并阻止浏览器直接打开文件；保留正文的普通文本拖放。离开、取消或切出窗口时清理拖放提示。
- 文件读取串行处理，读取期间暂不可提交；并发添加仍受 16 张限制，读取中清空会取消旧批次，避免图片随后重新出现。
- `reference-drop.mjs` 独立封装拖放事件，4 个 Node 回归覆盖文件接收、嵌套进入/离开、取消/文本拖放以及多文件顺序。浏览器工具不支持 OS 文件拖放注入，此部分为真实产品事件模块的自动回归；文件选择器与缩略图交互已在实际浏览器验证。
- 实际 UI 无需选择模式，2 张参考任务 `95c3fcb4edd64024aed06d184eda6adf` 与清空后的文字任务 `68c4776f0d5d41a7b1ea5d1dad7ad904` 均完成，后端记录 reference_count 分别为 2、0。
- 验证：15 个 Python 用例、4 个 Node 拖放用例、模块语法与 diff 检查通过。证据 `.tmp/image-studio-reference-grid/generation-checks.json`、`reference-grid.png`；当前用户的 7872 预览已刷新。

## 图片页布局与配色重排（2026-10-17）

- 修改 `web/image-studio/index.html`、`styles.css`、`app.js`。从三列独立卡片改为左侧创作参数、右侧大预览、底部横向图库；任务记录折叠为按需展开的浮层。
- 顶部改为紧凑工具栏，移除重复英文品牌、演示标签、大段流程说明与直接展示的后端地址；连接详情保留在状态提示中。
- 按主工作台的实际颜色令牌统一星夜黑、象牙白、醇享白：背景、面板、输入框、边框、文字、主按钮和圆角；绿色仅用于就绪/任务状态，移除大面积薄荷绿按钮。
- 常用桌面尺寸下只有参数内容按需滚动，生成按钮与图片操作始终可见；Seed 收入“更多参数”。窄屏自然切换单列，未出现横向溢出。
- 实际验证 1280×820、1280×720、默认 874×892 与 560×720。1280×720 时数量输入完整位于参数滚动区内，生成和首帧按钮均在可视区；桌面图片页无外层滚动条。
- 参考图继续编辑/清空、任务记录开合、原图放大/关闭，以及带入视频首帧均通过；原视频创作描述保持原样。主题测试完成后恢复星夜黑。
- 验证使用连接正式 7860 API 的 7872 前端预览，当前用户浏览器已刷新到新版；这些资源由 API 动态提供，桌面端刷新即可加载，不需要重建后端或模型依赖。
- `pytest tests/test_image_studio.py tests/test_workbench_frontend_bundle.py -q`：15 passed；`node --check web/image-studio/app.js` 与 `git diff --check` 通过。未为纯布局改动重复 GPU 生成或增加实现镜像测试。
- 截图与几何记录：`.tmp/image-studio-layout/final-1280x820.png`、`1280x720-ivory.png`、`1280x720-pure.png`、`layout-checks.json`。临时尺寸已恢复，未发布应用更新。

## 正式集成进度（2026-10-17）

- 三份 Qwen 权重已复制至 `vendor/ComfyUI/models`，大小和 SHA-256 与原项目完全一致，总计 15,902,864,624 bytes；原 Qwen 项目未修改。
- 公共后端基于原 H3 0.33.4，PyTorch 2.11.0+cu128、comfy-kitchen 0.2.31、comfy-aimdo 0.4.13 保持不变，仅新增 gguf 0.19.0。
- 六个核心文件的补丁均为插入，没有删除或改写任何原代码；新增 Qwen 架构、潜空间、VAE 及专用编码器分支。H3 模型/采样器/内存管理保持原实现。
- `scripts/qwen21-backport` 保存新增实现、严格的输入/输出哈希补丁和 GPL 许可；`scripts/apply_qwen21_backport.py` 可重复安装，未知源文件拒绝覆盖。
- 隔离验证 `.tmp/h3-qwen21-backport/ComfyUI` 已真实完成文生图、参考图编辑、H3 首尾帧标准视频、Ref2VA + Sage、首帧 Turbo + Sage、切回生图。所有任务来自同一个 8191 后端；验证实例随后停止。
- 原 `scripts/h3-dependencies.json`（20261016-1）保留，未使用图片的用户继续按 H3 稳定清单启动。图片功能使用 `scripts/qwen21-dependencies.json` 的独立完整快照（20261017-1）；首次图片任务在同一 GPU 锁内安装兼容代码，再激活该快照并启动同一后端。
- 模型由 `scripts/qwen21-models.json` 描述，首次图片任务自动补齐，下载不占 GPU 锁；图片模型缺失或下载失败不会阻止尚未启用图片功能的 H3 视频任务。
- 魔塔公开核查：Comfy-Org 的编码器和 VAE 已存在，固定到 5dc8a8352312860d67e07cc9bee310dc7ed3e55c，元数据大小/SHA 与匿名 Range 下载均通过；UC-Q6_K 原模型不存在于已查魔塔仓库，已补齐本项目新目录的 512MB 分卷。11 卷及合并清单全部上传成功，每卷元数据大小/SHA 与匿名 Range 均通过；客户端合并后再次校验原主模型整文件 SHA。
- 实际上游模型许可为 Qwen RESEARCH LICENSE（非商用研究评估），不是 Apache-2.0。已保存 `third_party/qwen-image21/LICENSE`、`NOTICE`，随模型与安装器附带，图片页注明实际使用范围。
- 仅发布独立资源到魔塔，不更新应用 `updates/latest.json`，不向 GitHub 推送。
- 模型公开清单：`https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/image-models/qwen21-uc-q6k-1/manifest.json`。`scripts/installer/check_h3_release.py --verify-remote` 最终检查通过：稳定 H3、Qwen 完整快照两组清单与 ZIP 均匹配、所有模型资源公开可用。证据 `.tmp/h3-qwen21-backport/final-release-contract.json`、`modelscope-model-verification.json`。

## 正式本机验收与恢复证据

- Qwen 完整兼容快照 `20261017-1` 已通过既定脚本发布；节点包 21,115,382 bytes（SHA `373d1c3a6acdf0d69ebaf029f599d153a7c3806af71f14a0004a635efe41e733`），后端包 55,267,099 bytes（SHA `9c60b1125f5f761ebace3e754a3a101bdea0fcd5379a21b2adc5765213a7216e`）。两包均已匿名完整下载并校验。
- `scripts/validate_qwen21_dependencies.py` 从全新同版本空目录完成公开下载恢复，损坏源码可从已验证缓存离线修复；第二次启动不联网；原稳定 H3 清单仍可离线使用，测试用户模型保持原样；实际启动恢复的 CPU 后端确认 Qwen、H3、内存优化和深度控制节点均已注册。证据 `.tmp/qwen21-dependency-recovery-20261017/verification.json`。
- 本机正常 `7860` API 首次图片任务真实自动下载/安装兼容快照，激活 `outputs/runtime/qwen-compat-active.json`，启动原 `vendor/ComfyUI/main.py` 的 `8188`。不使用额外模型路径、不引用 Qwen 项目 Python；实际 `/system_stats` 确认核心 0.33.4、PyTorch 2.11.0+cu128，保留原 DynamicVRAM 启动方式。
- 正式图片任务 `e59bb768b2c04c619a3d00241d306c26`，prompt `2d72dade-a9c5-45e6-ab47-e3954e0ddb70`，512×512、8 步、seed 443；结果 `703a9883598943da8baf95a653d65482`。首次总耗时约 65 秒，包含自动安装，开始生成后约 24 秒完成。
- 工作台实际点击“用作视频首帧”后提交视频任务 `85c1aea0-fc34-49d5-98d4-1dc1a1706c65`，Comfy prompt `3b4f6be6-a5b4-4d3b-982d-97256d661960`，约 102 秒完成；成片 `outputs/web/本地H3-286-LWai-20261017-004542.mp4`，H.264/AAC、512×512、24 FPS、39 帧、1.625 秒（请求 1 秒，按 H3 帧网格取整）。完整 FFmpeg 解码通过，归档首帧与源 PNG 的 RGB 尺寸/像素完全一致。
- 视频完成后通过正常 `/v1/images/generations` API 进行真实参考图编辑；任务 `25965f0e56fe43ed91ffe248279c1fe7`，prompt `cca6b29f-ca1d-4111-b0b8-be9b5992f3fb`，结果 `b0f92402b04a4e35bbad68706aef0849`：同一只猫和茶壶从日光改为蓝色雨夜，后端约 31 秒；API 回传真实图片 URL。
- 重新启动 API 后，图片任务、图库与视频历史仍可回读；正式兼容依赖二次核查在禁止下载的情况下通过。汇总 `.tmp/h3-qwen21-backport/formal-verification.json`。
- 桌面 EXE 已本机构建并更新至根目录；Computer Use 实际控件树确认内嵌页连接 7860、读取 8188 结果。原生窗口截图/坐标工具不可用，因此按钮交接与最终视觉验证使用同一桌面前端的 7872 浏览器预览，它代理到正式 7860 API，不创建第二个任务服务。截图 `formal-image-ui.png`、`formal-video-ui.png`。
- 验收中发现 Windows `nvidia-smi` 本地编码诊断使 UTF-8 读线程失败，导致资源预检 500。两个 GPU 查询改为容错解码、兼容空输出；实际非 UTF-8 子进程回归通过，正式 `/api/preflight` 已返回 200。详见 `避坑指南/Qwen21接入H3与资源补齐.md`。
- 必要本机恢复备份：`backup/v051-qwen21-backport/original-core.zip` 和 `MiniMax-H3-Workbench-before.exe`；模型及用户作品未删除。轻量安装器不夹带这些本机备份或模型。

## 目标与边界

基于 `G:/app/qwen2.1` 的真实 Qwen Image 2.1 GGUF 工作流，为 H3 工作台添加图片创作页面，支持文生图、参考图编辑、异步任务、图库和 OpenAI 兼容生成接口。生成后明确点击进入视频页面，追加所选图片作为多参考素材；跳转不自动提交视频任务。

图片与视频共用 ComfyUI 地址及 H3 现有 GPU 锁，避免独立推理进程争抢显存。演示环境可复用相邻 Qwen 项目的模型和 Python，采用隔离的兼容后端目录，不覆盖两个项目已有运行时、图库和账号库。原 H3 依赖补齐、升级清单和正式发布流程保持有效。本次不发布安装包，不递增正式版本。

## 验收

- 图片创作页可实际生成并展示 PNG，支持上传参考图、查询任务和刷新恢复。
- 同一 ComfyUI 实际先生成图片，再以该图片完成一条 H3 短视频；记录两个 prompt ID 与端口。
- 浏览器与桌面入口的参考图交接正确，原提示词、首尾帧与素材不会被静默覆盖。
- 参数错误、缺模型或节点、任务失败和服务重启有明确反馈，不伪造进度。
- 新接口验证、受影响回归检查和浏览器截图通过；仅提交本任务文件，保护已有 126 文档及未跟踪配置数据。

## 运行入口

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts/start_image_studio_demo.ps1
# 可选：-QwenRoot <Qwen项目目录> -WebPort 7871 -ComfyPort 8190 -WorkbenchPort 7872 -NoBrowser
.venv/Scripts/python.exe scripts/stop_image_studio_demo.py
```

- `http://127.0.0.1:7872/`：使用真实桌面前端的一体化浏览器演示。底部增加“图片创作”，点击结果的“用作视频参考图”切到视频工作台并追加到多参考素材。系统设置、更新等原生操作仍需桌面程序；演示不伪造生成结果或进度。
- `http://127.0.0.1:7871/image-studio/`：独立图片创作页。
- `http://127.0.0.1:7871/`：原 H3 Web 表单，支持 `?image_id=<ID>` 带入图片。
- `http://127.0.0.1:7871/docs`：实际 API 定义。
- `http://127.0.0.1:8190/`：两种生成共用的唯一演示 ComfyUI。

`prepare_image_studio_demo.py` 只复制 Qwen ComfyUI 源码和所需插件到 `.tmp/image-studio-demo/ComfyUI`，通过额外模型路径读取两项目现有权重。模型、Qwen 账号库与图库不复制、不覆盖。Qwen API 服务也不启动，不占用原项目的 8122/8192/8193。

演示图片、任务数据库及运行日志在 `.tmp/image-studio-demo/`，视频仍通过 H3 原有作品库保存到 `outputs/web/`。演示复用原有 H3 历史，不删除已有作品。停止脚本先核对记录 PID、入口脚本和工作目录，再结束演示进程树；不会按端口停止原工作台。

## 图片节点与 API

`app/image_studio.py` 持有与 `JobManager` 相同的 `ComfyClient`，使用同一个 `outputs/runtime/clone-gpu.lock`；图片、视频、克隆任务不会在本项目内同时抢占 GPU。图片任务和图库用 SQLite 持久化，服务重启后将中断任务标记为失败，保留已生成图片。事件可用时报告真实编码、采样和保存阶段，事件断开时不推算百分比。

`app/qwen_workflow.py` 移植真实 Qwen 工作流与参考图预处理：GGUF、INT8 编码器、BF16 VAE、CPU 无损 KV 缓存；首参考完整画幅；原生 2K 预算，4K 从 2K 放大并标明 `sampling_size` / `native_resolution`。

| 接口 | 行为 |
| --- | --- |
| `GET /api/image-studio/status` | 核对当前共用后端实际节点与三份权重，返回缺项及真实后端 URL |
| `POST /api/image-studio/jobs` | 异步提交，支持 prompt、model、size、quality、steps、seed、n、image |
| `GET /api/image-studio/jobs`、`GET /api/image-studio/jobs/{id}` | 最近任务与单任务状态、逐张结果、真实 prompt ID |
| `GET /api/image-studio/images`、`GET /api/image-studio/images/{id}` | 最近 100 张图片和元数据 |
| `GET /api/image-studio/images/{id}/file` | PNG 文件，同源预览、下载及视频首帧交接 |
| `GET /v1/models` | 本地 Qwen 模型 |
| `POST /v1/images/generations` | OpenAI 兼容同步图片生成，支持 URL/base64 输出及 data URL 参考图 |
| `POST /v1/images/edits` | multipart 多参考图编辑，支持重复 image 字段 |

图片 API 示例（7871/7872 均转入同一个节点）：

```json
{"prompt":"窗边的一只橘猫，柔和自然光","size":"1024x1024","steps":12,"n":1}
```

演示支持每次 1～8 张结果、最多 16 张参考图，单图 20MB；`seed` API 使用整数，页面限制为 JavaScript 可精确表示的安全整数。蒙版合成、BiRefNet 透明输出、原 Qwen 账号管理与助手配置未纳入本次演示；蒙版编辑明确返回 422。

## 实机验收记录（2026-10-16）

共用后端均为 `127.0.0.1:8190`，没有启动第二个图片推理进程。

- 文生图任务 `d103b7047f9240cb8c7a7da4a41b8a5d`，Comfy prompt `02541f89-d656-48e6-96e6-aea7febc8c4b`：1024×1024、12 步，后端约 74.43 秒；图片 ID `51e526f623c84ff5a3bdc74b2e4e69d2`。
- 页面按钮带入首帧后，H3 任务 `5b84cf57-c3a4-41bd-b3d2-61d5401618ef`，Comfy prompt `fe1f2982-2d65-49f8-a46b-f6b128360eef`：Square 512×512、请求 2 秒、8 步，任务约 197.34 秒；H3 帧网格使实际成片为 56 帧 / 2.333 秒。
- 成片 `outputs/web/本地H3-285-LWai-20261016-232455.mp4`，FFprobe 确认 H.264/AAC、24 FPS。抽帧可见同一只橘猫在原咖啡馆窗边连续转头。
- 源 PNG 与 H3 归档首帧 `h3_refs/first_0d79b71cc3f34efa99184504954d9636.png` 的 RGB 尺寸及像素完全一致。
- 在内嵌图片页点击“继续编辑”，保持猫与构图、改成晨光：任务 `2f635484a7854f1695f2f24e966403c4`，prompt `b5f9f371-3751-42f6-a90e-3c291fc48c61`，512×512、8 步，后端约 72.58 秒；结果 ID `d53383142d1144ca8ee309421d89add9`。
- `verification.json`、`video-verification.json`、`video-frames.png` 和运行日志保存在 `.tmp/image-studio-demo/`。
- 浏览器实际验证独立页、工作台内嵌页、首帧交接、参考图继续编辑、真实进度和结果；内嵌布局在当前 1280×720 视口下可直接看到视频交接按钮。

## 前阶段演示的接入边界（历史记录）

以下为定向回迁之前的演示结论，正式实现以文档前部的 2026-10-17 记录为准：原始 H3 ComfyUI 0.33.4 缺 Qwen 2.1 支持。演示验证了以 Qwen 0.37.0 为底座加载 H3 插件的首帧生成路径，不表示所有 Ref2VA、克隆、Turbo/Sage/NSFW 组合均完成新后端回归。0.37.0 下 H3 插件的实验 embedding-memory 优化会主动降级为后端默认生命周期；演示首帧任务实际成功。

正式发布前必须把选定的公共后端、GGUF 节点与兼容依赖纳入新的完整依赖版本，上传魔塔并通过既定构建/发布校验；不能以本机相邻项目路径或本次演示暂存目录作为升级包依赖。当前 `scripts/h3-dependencies.json` 及自动补齐入口保持不变，本次不递增 0.4.126，不发布魔塔安装包。

## 启动恢复验证

停止脚本实际停止了本次演示的三个服务，随后启动脚本重新组装并启动成功；原 7860 监听 PID `173984` 前后相同。API 回读确认两条图片任务仍为 `completed`，视频任务仍为 `done` 且文件可用；共用后端 `8190` 的依赖检查通过。最终代码已重新载入 API，透明背景请求明确返回 422。浏览器重新加载后恢复两张图片、生成参数及正常连接状态。最终截图：`.tmp/image-studio-demo/workbench-preview.png`。

## 追加：原 H3 后端直接加载验证

2026-10-16 按用户要求，直接使用 `vendor/ComfyUI/main.py`（0.33.4）与 H3 的 `.venv/Scripts/python.exe`，在临时端口 8191 启动 CPU 验证实例。只通过额外模型路径引用 Qwen 原模型，输入、输出、用户目录和日志置于 `.tmp/qwen-on-h3-validation/`，未替换原后端源码或安装 Python 包。

原样提交真实 Qwen 512×512、4 步最小工作流，HTTP 400：`missing_node_type`，首先报告 `UnetLoaderGGUF` 不存在。实际节点目录还缺少 `TextEncodeQwenImage21`、`QwenImage21Cache`；H3 的 `MiniMaxH3ImageToVideo` 节点存在。编码器和 VAE 文件名可枚举，不代表其架构已受支持。

为排除“只是缺 GGUF 插件”，另启独立 CPU 进程：从原 Qwen 项目临时导入 GGUF 节点，gguf Python 包仅复制到测试专用目录；明确断言 `comfy.sd` 来自 H3 的 `vendor/ComfyUI`，不加载 Qwen 的 Comfy 核心，然后实际读取三份权重：

| 组件 | 实际结果 |
| --- | --- |
| 主模型 `qwen-image-2.1-UC-Q6_K.gguf` | 加载失败：`ERROR: Could not detect model type`；原核心没有 `QwenImage21` 架构类 |
| 编码器 `qwen3vl_8b_int8_convrot.safetensors` | 可构造 `Qwen3VLTEModel_` 并完成 tokenize，但使用的是通用 `Qwen3VLTokenizer_`，不是已验证的 Qwen Image 2.1 专用编码路径；本项不能作为生图兼容结论 |
| VAE `qwen_image_2.1_vae_bf16.safetensors` | 加载失败，误入旧 `WanVAE` 构造，出现大量 `size mismatch`；例如实际 `encoder.conv1.weight` 为 `[96,4,1,3,3]`，旧实现期望 `[160,12,3,3,3]` |

结论：当前原 H3 后端不能直接运行 Qwen Image 2.1，问题包括主模型架构、VAE 实现及工作流节点；复制模型、符号链接或单独补 GGUF 均不足。没有进入原后端的 GPU 采样阶段，不声称完成原版生图。此前成功的图片和视频来自隔离的 0.37.0 公共后端，两者需明确区分。

证据：`.tmp/qwen-on-h3-validation/native-api-report.json`、`load-report.json`、`load_models.py`、`native-server.log`、`load-out.log`、`load-error.log`。临时 8191 验证实例已停止；原 7860 工作台及 7871/7872/8190 演示服务继续运行。
