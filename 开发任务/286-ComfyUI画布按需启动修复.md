[CODEX_LONG_TASK_CONTINUE_V3]

# ComfyUI 画布按需启动修复

- 当前状态：第二轮修复、目标回归、真实 ComfyUI 验收及 EXE 替换完成。当前运行的主程序与 Web 后台仍需用户整体退出再打开，才能载入第二轮代码。
- 下一步：用户从托盘退出并重新打开工作台，主程序和 Web 后台一起加载新代码；正常后端再次点击画布不等待进程归属或 GPU 统计。
- TODO：无待开发事项；等待用户方便时整体重启，不强制退出用户界面。
- 最近验证：第二轮外部模型故障隔离/恢复、原桥接兼容和真实浏览器超时后控制按钮/刷新恢复共 5 项通过；状态取消与超时消息 Node 回归 5 项通过。首轮 Rust 入口 5 项及 Python 15 项记录保留。
- branch/commit：修复独立分支 `fix/comfy-canvas-open`，首轮实现 `75316a47`、第二轮慢路径与 I/O 隔离实现 `90118f1a`；主目录 `feat/h3-ref2va-main-integration-20261107` 大量既有改动保持不动。当天 GitHub 已检查，本轮只本地提交、未 push。
- 阻塞：无代码或构建阻塞。桌面截图及输入受当前窗口环境限制，未声称已在运行中的旧 EXE 点选验证修复后的按钮；实际画布已通过独立 Edge 浏览器完整验收。

## 原因与改动

用户确认本机生成。原 `open_canvas` 只查询 `/api/status` 并要求 `ready=true`，但该综合状态会探测后端、检查 H3 节点并统计作品，且 HTTP 调用只有 2 秒读取期限；后端按需启动后，单击画布也不会发起启动，因此会永久提示等待。

现场另确认：ComfyUI 实际运行后 `/api/status` 仍返回 `ready=false`、`backend.ready=true`、`backend_start.state=failed`。日志明确为 `F:\models\text_encoders\qwen3.5_9b_int8_convrot.safetensors` 返回 WinError 1117，影响 `CLIPLoader.INPUT_TYPES` 的目录枚举，进而使 H3 节点检查失败。画布本身可正常加载，所以不能以生成就绪作为打开画布的条件。未删除或更改外部模型文件。

桌面入口改为检查运行地址文件中的实际 ComfyUI 端口。已监听直接打开，避开模型加载期间综合状态超时及 H3 节点缺失；未监听只调用一次已有 `/api/comfy/start`，由现有流程补齐依赖并保护单实例，最多等待 180 秒。保留加速方案对应的工作流 URL，未修改生成、模型或输入输出数据。

## 验收

- 已监听不调用启动，也不依赖综合状态接口。
- 未监听启动一次，等待端口可用；启动失败或超时有明确反馈。
- 实际本机 ComfyUI 首页与 system_stats 可访问；构建程序包含修复。
- 仅独立修复文件进入提交，不提交主目录既有改动、模型、缓存或输入输出。

## 验证说明

`rustc --test desktop-workbench/src-tauri/src/canvas.rs`：5 passed，覆盖已运行复用、按需启动一次、等待、错误传递、超时和真实监听 socket。

原始 Python 回归 14 passed/1 failed；失败是既有并发启动测试对全局 `subprocess.Popen` 的计数把 GPU 容量探测的子进程也算入（2 而不是 1）。仅在测试进程固定 `app.h3_memory.gpu_memory_total_gb=16`、保持实际启动命令构造后，全部 15 passed；未修改后端源码或放宽断言。包括最初尝试粗粒度 mock 启动命令导致的两个端口断言失败，也未计为通过。

浏览器截图及结构证据：`.tmp/comfy286-browser-ready.png`、`.tmp/comfy286-browser-ready.json`，显示完整 SageAttention 工作流和 0 个活动任务。首次 3 秒截图仍为启动画面，后改为等待实际 DOM 内容完成，不能将首次 HTTP 200 当作完整画布验收。

首次离线构建缺缓存；联网发现 Cargo 使用失效的 127.0.0.1:7890 代理。仅为当前构建进程设置 `CARGO_HTTP_PROXY=''` 后依赖下载和编译继续，未更改全局代理设置。按当前主目录完整源码构建本地 EXE，未制作安装包、发布或修改 latest。

最终 `cargo build --release --manifest-path desktop-workbench/src-tauri/Cargo.toml` 成功，耗时 5 分 19 秒，6 个原有 assistant.rs 未使用函数警告。版本保持 0.4.167；只做本机修复，不递增正式版本。

本机新 EXE：`G:/app/minimax/MiniMax-H3-Workbench.exe`，11,672,576 字节。原 EXE 移到 `.tmp/comfy286-original.exe`，11,738,112 字节；原运行进程保留，不强制关闭。替换后通过 SHA-256 比对构建输出与安装入口，确认一致。修复分支只提交 main.rs 的入口增量、canvas.rs 及本任务记录/避坑说明，不包含主目录其他未提交源码。

新 EXE SHA-256：`d22a2ebb3805322fb3f03ea6e50fcbf523d3693b6c0c5a7202e02c08b4a18c8a`。

## 第二轮：状态读取超时与打开等待（2026-11-08）

用户已通过托盘退出并重新打开第一轮 EXE，日志可确认 observer_pid 3186484。出现“服务状态读取失败：signal timed out”，同时反馈打开 ComfyUI 等待很久。首轮只修复生成就绪限制，没有覆盖入口仍执行的慢 PowerShell/CIM 归属查询，也没有修复坏文件拖累全节点目录。

现场服务仍在线：node-info 2.38 秒、resources 2.50 秒、Comfy system_stats 3.80 秒、queue 3.73 秒；综合 status 5.45 秒且 backend_start 仍因 CLIPLoader 失败。队列空闲。没有把这些观测描述为服务已经停止。

- `open_canvas` 改用已知 Web 端口的快速监听探测，不再在打开页面前执行 PowerShell/CIM 进程归属诊断。
- `build_status` 高频后端监听读取移除进程归属诊断；停止/重启操作仍保留原严格归属检查。托管 Web 子进程状态仍由 Child 句柄检测。
- 读取综合状态失败后保留本轮已确认的服务运行状态，停止/重启按钮可用；不把未读到的生成状态伪装成 ready。
- 浏览器 TimeoutError 转为中文提示，保留来源切换 AbortError 语义。
- 外部模型桥按文件隔离 OSError，保留注册信息；I/O 故障短缓存 30 秒，避免一次节点目录请求多次访问坏文件，恢复后自动重试出现。不删除、不移动模型或配置。
- 浏览器生成资源仅同步 demo-runtime.js/status-refresh.js 及这两项 manifest 哈希，保留其他现有改动；本次没有公开发布。

进一步定位到存活探测本身使用 `/system_stats` 且超时只有 3 秒。实际该接口在空队列也需约 3.735 秒，导致正常后端连续误报 busy、启动检测迟迟不通过。ComfyUI 源码 `GET /prompt` 仅读取队列计数，不查询 CUDA 显存；现将 `probe()` 和 `_is_ready()` 改用该轻量 GET。GPU 能力识别仍读取真正的 system_stats，没有伪造 GPU 或 ready 结果。

实际 ComfyUI 已通过现有受管重启流程装载新外部模型桥（空队列下进行，队列有任务时原流程会等待）。节点目录 1794 项、CLIPLoader 存在，读取 0.844 秒；坏文件只发警告，不再让正常节点元数据消失。新客户端对真实服务的三次存活检查 0.047/0.031/0.032 秒。新代码通过真实 FastAPI TestClient 调用完整 status：首次 1.266 秒、后两次均 0.031 秒，ready=true、h3_nodes.ok=true、missing=[]。这是新后端代码的实际接口验收；当前运行中的旧 Web 进程需整体重启后才使用新实现，未声称已热更新该 Python 进程。

原生画布入口用相同 Rust 模块、实际 Web/Comfy 监听 socket 验证，两次连接及复用检查合计 2.512 毫秒，未调用启动。实际新 Edge 浏览器加载已运行的 ComfyUI 并显示 SageAttention 工作流耗时 5.156 秒，pageerrors=0；这是已有后端上的新浏览器加载，不是 Python/ComfyUI 首次冷启动耗时。证据 `.tmp/comfy286-round2-ready.{png,json}`。

第二轮 release EXE 构建成功，耗时 3 分 32 秒；原 6 项未使用函数警告不变。已替换 `MiniMax-H3-Workbench.exe`（11,671,552 字节），SHA-256 `5680c66d5fa87b751d0bdb383cc907295d287255a2a57ec68ea8aff67c75bb2a`，与构建输出一致。第一轮 EXE 保留为 `.tmp/comfy286-before-status-fix.exe`，最初原版恢复点继续保留。未强制关闭当前用户进程。

新增目标回归已通过：真实轻量健康 GET、外部模型 I/O 隔离/缓存/自动恢复、真实浏览器 8 秒超时后保留控制按钮并刷新恢复，及原启动 API 共 7 项；状态取消/超时 Node 回归 5 项通过。原服务启停浏览器 4 项通过。扩展端口发现用例 5 项失败，涉及既有工作流中心在端口发现前访问默认 7860 及旧克隆选择器；在测试进程撤去本轮运行时增量后，相同 5 项全部复现，证据 `.tmp/comfy286-baseline-endpoints.log`。未修改这些不属于本次目标的既有功能或降低断言。

第二轮最终启动单实例/API/工作流/轻量健康与坏文件隔离组合回归 19 passed（沿用固定 GPU 容量的测试隔离，不更改任何断言）。独立分支仅本任务 14 个文件提交；主工作区及分支原有 web/image-studio/app.js 变动没有纳入。
