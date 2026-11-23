# [CODEX_LONG_TASK_CONTINUE_V3] DLSS 视频超分适配与实测

- 当前状态：Windows 工作台 0.4.185 已发布到魔塔，自动更新入口已生效。
- 下一步：无发布待办。
- TODO：无。
- 最近验证：RTX 4070 Ti SUPER、驱动 580.97。新 H3 火车样片 608×352 放大到 1216×704，原片与成片均 73 帧、24 FPS、视频时长 3.041667 秒。逐帧时间戳一致，97 个 AAC 包的 SHA-256、时间戳与时长一致。两个文件完整解码通过。工作台接口超分 7.65 秒。
- Git：发布分支 `release/workbench-0.4.185-dlss`，构建源码 `4654c48a`。开发分支 `feat/dlss-video-super-resolution`。
- 阻塞：无发布阻塞。现有 Topaz 窄窗用例的基线问题见下文。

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
