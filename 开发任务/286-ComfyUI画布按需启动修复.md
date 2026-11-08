[CODEX_LONG_TASK_CONTINUE_V3]

# ComfyUI 画布按需启动修复

- 当前状态：代码修复、回归、release 编译和本机 EXE 替换完成；当前仍运行旧进程，用户退出托盘再打开后使用修复版。
- 下一步：用户退出托盘中的工作台后重新打开，按钮即使用新逻辑；外部 F 盘 I/O 错误单独排查，不属于本次画布入口修复。
- TODO：无待开发事项；等待用户方便时重启界面，不强制终止用户程序。
- 最近验证：Rust 入口 5 项通过；启动 API、单实例、工作流 15 项通过（固定 GPU 容量以隔离探测子进程）。实际 ComfyUI 首页 200、system_stats 正常，Edge 完整加载 SageAttention 画布且 pageerrors=0。
- branch/commit：修复独立分支 `fix/comfy-canvas-open`，实现提交 `75316a47`；主目录 `feat/h3-ref2va-main-integration-20261107` 大量既有改动保持不动。当天 GitHub 已检查，本轮只本地提交、未 push。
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
