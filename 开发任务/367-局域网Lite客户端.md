# 367 局域网 Lite 客户端

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：已完成，独立 Lite 安装器和免安装 EXE 已交付到 `F:/app/minimax/release/lite/`。
- 下一步：在目标局域网安装客户端并连接已启用服务器模式的完整版工作台。
- TODO：本轮无实现遗留；真实 GPU 推理与跨物理机器验收未执行。
- 最近验证：17 项 Node 归档/LAN 检查通过；真实 WebView2/Tauri IPC 联调通过（18.13 秒）：仅局域网连接、禁用命令不注册、图片/视频自动本机保存、离线作品和状态恢复。安装器解包仅含 EXE 与说明，EXE 哈希一致。
- 分支：`feat/lan-lite`；工作区：`F:/app/minimax/.tmp/lan-lite/source`。
- 基线：`af04e594`，包含累计 0.4.200；主工作区已有改动保持原样。
- Git：当天同步标记已为 2026-11-30，本轮仅本地提交。

## 验收范围

独立名称 MiniMax Studio Lite；无 Python、ComfyUI、模型、AI 助手、API 配置和生成设置。所有生成经局域网服务器执行，客户端仅做素材上传、状态显示和作品落盘。保留创建时的画幅、时长等参数，运行配置由服务器维护。原生 IPC 仅注册连接、作品和文件命令。配置与作品默认位于 `%LOCALAPPDATA%/MiniMax Studio Lite`，不复用完整版数据。服务器沿用完整依赖管理流程。

不覆盖现有安装、不修改正式版本号、不发布公网更新。

## 实现与验证说明

- 原生使用 `lite` feature 和独立配置，入口只注册 LAN、作品归档与文件操作；不进入完整版服务监控、升级恢复或本机计算启动路径。完整版本的默认构建仍走原入口。
- 前端源码在 `desktop-workbench/lite/`，`npm run build:lite` 仅复制 8 项轻量资源到 `lite-dist` 并嵌入 EXE；`scripts/installer/build_lite.ps1` 构建独立 AppId 的安装器，不更新公开通道。
- 归档复用原有大小/SHA 校验与确认清理流程；任务以稳定服务器 ID 记录，避免原生代理端口变化导致重复归档。公共归档模块新增可选身份参数，默认行为不变，Web 副本和对应 manifest 项同步。
- `tests/test_lite_native.py` 需要 `MINIMAX_LITE_TEST_EXE` 指向 Lite 测试包；测试配置仅在 `tauri.lite.conf.json` 的窗口增加 `additionalBrowserArgs=--remote-debugging-port=59378`，并设置 `MINIMAX_LITE_CDP_PORT=59378`。生产包不包含该调试端口。测试配置临时生成，不提交。
- 联调使用同机真实 Rust 客户端和隔离 Python 服务器，计算只复制 CPU 生成的样片；不调用真实模型、不连接实际算力账号。截图位于 `F:/app/minimax/.tmp/lan-lite/verification2/`。
- 通用 Web 同步检查发现基线自带的旧副本差异（vendor、工作流图、clone-center/app.js、reference-image.js、版本/镜头清单等），未把无关文件混入本任务。本次公共归档文件单独同步并更新其 manifest 哈希。

## 最终验收与交付

- 最终真实 WebView2/Tauri/Rust HTTP 联调 1 项通过（22.54 秒）：禁止公网地址、禁用服务与助手命令、参考图上传复用、图片/视频调度、本机归档、H.264 播放、轮询 3 秒期间同一播放器持续播放、断开后离线查看、页面重载恢复；服务器记录没有助手调用。
- 17 项 Node LAN/归档回归通过，包含稳定服务器身份与代理端口变化用例；JS 语法检查、相关 Web 副本和 manifest 哈希、Git diff 检查通过。
- 测试夹具补充生产中已有的参考素材读取路由，以覆盖带参考图的图片创作。第一次扩展检查的图片排队超时源于夹具缺此路由，补齐后上述完整检查通过。
- 修复 Lite 作品库每次任务轮询重建播放器的问题：仅在作品内容/路径变化时重建作品卡片，播放不再被轮询重置。
- 最终生产程序不包含测试调试端口，Release 构建通过。安装器重新解包只有 EXE 与说明，EXE 与构建产物逐字节一致；包内程序启动检查标题为 MiniMax Studio Lite；客户端隔离目录无 Python/ComfyUI 运行时。
- EXE：8,422,912 字节，SHA-256 `7434f30d24f1358302af9ca8b0756cdfbbb8828db2117ee5e7bc2b2dde8fc2a0`。
- 安装器：4,989,021 字节，SHA-256 `208b924c238081df5f693d2b51d27d48d5ca426e25f3e318073739db631b6c61`。
- 最终截图与样片在 `F:/app/minimax/.tmp/lan-lite/verification4/`；实际安装器解包在 `F:/app/minimax/.tmp/lan-lite/unpacked-final/`。测试包已移至 `.tmp/lan-lite/artifacts/`，交付目录只保留正式 Lite 产物。
- 未覆盖原工作台、未发布公网、未修改正式版本号或累计发布状态；按当天规则仅本地提交，不推送。

- 功能源码提交：`a6de1f0c8e7cf2ec152b959c8725c733fbf303f7`。构建与验收凭据：`F:/app/minimax/release/lite/lite-build-receipt.json`；后续文档提交不改变此构建源码点。
