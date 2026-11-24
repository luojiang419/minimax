# [CODEX_LONG_TASK_CONTINUE_V3] DLSS 视频超分适配与实测

- 当前状态：本机已切换到 DLSS 5 Neural Rendering，运行时已安装，Windows 桌面启动程序已替换。当前打开的桌面窗口重开后会载入新版界面。
- 下一步：如需正式发布，按最新累计发布分支合并本次提交并完成标准发布验收。
- 最近验证：RTX 4070 Ti SUPER、驱动 580.97，用工作台作品入口将现有 608×352 火车样片导出为 1216×704、1016×588 和 2432×1408，均通过 NGX Feature 18、时间戳、原音轨和完整解码验证。
- Git：开发分支 `feat/dlss-video-super-resolution`，实现提交 `7293c17e`，仅本地提交。
- 阻塞：本机接入和验证已完成。

## DLSS 5 接入与验证

工作台继续使用 `dlss` 引擎设置，作品、批量超分和克隆共用 `app/dlss_upscale.py`。接入 D3D12 工作进程、OpenCV DIS 光流和场景切换重置。FFmpeg 保留固定帧率 SDR 工作流和原音轨复制，沿用 1.25× 至 4× 的自定义输出倍率。上游模式按目标倍率匹配，必要时用 Lanczos 调整到精确导出尺寸。归档前必须核对本次 ReShade 日志中的 Feature 18 执行证据。新成片使用 `-dlss5-倍率x` 后缀，作品仍识别 `-dlss-倍率x` 的旧成片。客户端固定来源为 [Blueforcer 提交 796ed592](https://github.com/Blueforcer/ComfyUI-DLSS5-Enhancer/tree/796ed5927a202ba50b5c929cd08e16b365041162)。

在工作台根目录运行 `runtime/python/python.exe -m scripts.install_dlss5_runtime` 可按发布包 SHA-256 校验后安装原生组件。本机已安装 v3.0 至 `runtime/dlss5-v3.0`。当前运行时先通过 DLSS 放大，再在输出分辨率执行签名版 Feature 18。RTX 30 系列另需上游验证过的运行时配对。来源见 [DLSS 5 Visual Enhancer v3.0](https://github.com/Merserk/dlss5-visual-enhancer/releases/tag/v3.0)。

| 作品入口实测 | 成片尺寸 | 任务耗时 | 回执 |
| --- | --- | --- | --- |
| 2× | 1216×704 | 10.77 秒 | `e65b7fe5-1f08-43c5-bd45-132cdd6a08c1` |
| 1.67× | 1016×588 | 10.49 秒 | `19b1a102-c088-4ad6-8119-6e0ffe447a1f` |
| 4× | 2432×1408 | 10.77 秒 | `fca58fd4-fa99-4950-84c9-a81eeb2d9443` |

三份成片均为 73 帧、24 FPS、3.041667 秒。逐帧时间戳一致，97 个 AAC 包的 SHA-256、PTS、DTS 和时长逐项一致。三份成片均完整解码。原片和旧 2× 成片的哈希一致性已复验，测试后恢复原超分设置。成片保存在 `outputs/web`，证据、抽帧对比和界面截图位于 `outputs/dlss5-validation324`。本次使用已有 H3 视频。

4× 实测先以 DLSS 5 的 3× Ultra Performance 模式放大至 1824×1056 并执行 Feature 18，再以 Lanczos 导出 2432×1408。原片及旧版 4× 成片的 SHA-256 均复核一致，测试后恢复原设置。证据见 `outputs/dlss5-validation324/workbench-4x-verification.json` 和 `ReShade-4x.log`。

59 项定向 Python 与浏览器回归、1 项 Rust 文件名回归通过。核对了 10 项 DLSS 5 安装器源码与许可载荷和 3 项 Web 资源哈希。桌面程序从已发布 0.4.187 源码 `f15d3e01` 叠加本次界面和文件名更改后构建，本机启动程序 SHA-256 为 `e945366c8ab80eeab07ba2cb4fdd058d1932f0f96c7df5f7eda3ce388bd8c5ee`，旧启动程序备份于 `.tmp/dlss5-workbench-original-0.4.186.exe`。公开发布状态仍为 0.4.187。

已删除本次用于安装的临时上游 ZIP，共 466,919,995 字节，F 盘可用空间增加 466,923,520 字节。运行时和验证产物保留。

## 实现

原生工作进程通过 NVIDIA DLSS SDK 310.7.0 的 NGX D3D11 接口执行 2× Super Resolution。普通视频缺少渲染深度、物体运动矢量和抖动数据，使用常量深度、零运动矢量并在每一帧重置历史。输入范围为固定帧率 SDR 视频。FFmpeg 解码与编码，通过流复制保留原音轨。GPU 锁、显存交接和成功后原子归档沿用作品和克隆的现有流程。

`scripts/build_dlss_worker.ps1` 用官方固定版本和 SHA-256 校验构建本机组件，输出至 `runtime/dlss`，安装后探测 GPU。可用 `-SdkDir` 指向本机已有同版本 SDK。本机组件已安装并通过探测。

## 实测

H3 生成任务 `9c8d07a8-0eaa-42f6-a4fb-c5f97a3cc0d9`，工作台超分任务 `8bc138a2-1a86-44a4-b681-22944a6f538f`。原片、2× 成片、三处等倍率抽帧对比和证据在 `outputs/dlss-validation324`。火车轮廓和车体纹理可见细微变化，细小铭牌仍难以辨认。另用短 H3 样片检查 NGX 日志，记录了 `NGX evaluated 39 frames`。

目标后端回归通过 53 项。旧 Topaz 页面压力用例的失败已用提交前的 HTML 和 JS 复现。验证结束恢复原有超分设置。

## 自定义放大倍数

前端保存设置后，作品、批量超分和克隆将倍数传给 NGX，输出宽高四舍五入到最近的偶数像素。已有 DLSS 设置按 2× 读取，2× 成片路径继续沿用。新倍率以对应的 `-dlss-倍率x` 后缀归档，作品能识别新旧变体。

RTX 4070 Ti SUPER 通过 Edge 设置页保存后，对同一 608×352 原片实测 1.25×、1.67×、4×，分别得到 760×440、1016×588、2432×1408。成片都保留 73 帧及相同逐帧时间戳，97 个 AAC 包原样保留，通过完整解码。保存后刷新正确恢复 1.67×，4.01× 未写入设置。设置截图、视频和媒体记录见 `outputs/dlss-validation324`。测试后恢复原有超分设置。

相关 Python 和浏览器回归通过 62 项，批量跳过新增变体的回归通过。Rust `cargo check` 和独立视频命名测试通过。Tauri 整体测试命令读到了旧 G 盘的构建缓存路径，命名用例改用独立临时项目执行。两项旧云端页面用例在进入超分前找不到导航控件，基线 HTML 同样缺少这些控件。

## 魔塔发布候选

2026-11-23 开始累计发布。匿名读取魔塔 `updates/latest.json` 确认 0.4.182 已公开，0.4.184 和 0.4.185 正式路径均为 404。从 0.4.182 发布记录 `3d90fa7c` 创建独立分支 `release/workbench-0.4.185-dlss-candidate`，合入 Krea V9.1 标识修复 `5befef70`、本地助手 `56d36638`、`45af20b6`、`f1a10550` 和 `40d1cdab`，以及 DLSS `ec834b7f` 和 `a27a7207`。0.4.183 的撤回状态和源码分支保留。未提交的 ARM 兼容和 Heretic PE 改动留在原工作区。

构建源码 `4654c48a`。标准安装器为 56,896,092 字节，SHA-256 `b1997512de109aa72efec6e07409dfc54178ade5aac2fffd885498a916e68d1b`。经 Inno 实际解包，580 项应用载荷、230 项 Web 资源、34 组累计能力和原生版本 0.4.185 核对通过。源码和包内均通过 77 项定向测试。解包版通过实际 Edge 交互以及 RTX 4070 Ti SUPER 的 1.67× GPU 超分，输出 1016×588、39 帧、24 FPS，逐帧时间戳和 52 个音频包一致，完整解码成功。凭据位于 `release/workbench-upgrade-0.4.185-dlss-candidate/`。

安装器包含 NVIDIA DLSS SDK 310.7.0 的二进制组件和许可。用户确认已有 NVIDIA 商业发布通知和商标使用审批记录。官方许可为 <https://github.com/NVIDIA/DLSS/blob/v310.7.0/LICENSE.txt>。

标准脚本复用已发布依赖，校验了 416 个可公开下载条目后上传安装器，匿名完整回下载通过后更新 `updates/latest.json`。2026-11-23 23:03:37（北京时间）复验普通和去缓存索引均为 0.4.185，匿名完整下载与安装包大小和 SHA-256 一致，偏移 0 和 1024 的 Range 均返回 206 且内容一致。记录见 `final-public-verification.json`。

[魔塔 Windows 安装包](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.185/MiniMax-H3-Workbench-Setup-0.4.185.exe)
