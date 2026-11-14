# 289-MiniMax图片模型接入

[CODEX_LONG_TASK_CONTINUE_V3]

当前状态：本机部署、真实生成及页面验收完成；本任务修改已独立暂存并验证，提交标识见本分支最新feat(images)记录。
下一步：本地安装版更新已完成，正常打开图片创作页选择 MiniMax Image；无线上发布。
TODO：无本机接入阻塞。原生4K、多参考图上限及透明背景未在本轮穷尽实测。
最近验证：79项后端回归通过；Edge真实页面提交成功、脚本错误0；主服务2K文生图13.7秒，单图编辑33.4秒。
Git：分支 feat/minimax-image-studio，起点 aaeb34d7；只暂存本任务新增文件及共享文件内本任务修改，既有未提交功能保留。未push。

## 交付与验收

- 页面保留Qwen Image、Krea2，新增MiniMax Image；批量、种子、画幅、参考图片、图库、下载复用现有服务。模型切换固定6步CFG1，拒绝不兼容采样参数/蒙版；4K标注原生。低于4MP时在至少4MP画布采样再缩小导出。
- 新模型 `minimax_h3_image_pruned_w4a8.safetensors`，12549794530字节，SHA256 `517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb`。
- 图片VAE `minimax_h3_image_vae_fp16.safetensors`，1168505312字节，SHA256 `d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af`。
- 两项均由Comfy-Org魔搭仓库下载并完整校验；仅新增约13.72GB，不下载BF16/INT8生图重复版本或扩写模型。复用既有27141342152字节H3 INT8编码器。
- ComfyUI原版0.43定向回补0.45.2图片支持，GPL来源及逐文件哈希在 `comfy_extensions/minimax_image_compat`；原文件备份 `backup/v059-minimax-image-core`。兼容层在原依赖校验与启动链路衔接，避免被旧包覆盖；保留VSA gate完整性检查。
- 2K文生图任务 `fd95ec91f3f1462b8cca3d209bce7052`，图片服务44.6秒，后端43.15秒，输出红茶壶，已视觉检查。
- Edge当前页面真实上传单图、提交编辑任务 `de14cfb0dc92418f90b92f437dcd523e`，2K、33.4秒，后端31.70秒，红茶壶成功改蓝；截图及原图已检查，浏览器脚本错误0。
- 正常主服务7860页面再提交2K文生图 `a227476c322d47fd97061682aecf5f50`，13.7秒，后端12.33秒，图片 `d2d0330659374228a2526591abc4892a.png` 进入正常作品库；页面脚本错误0。
- 证据 `outputs/minimax-image289/`，含任务JSON、浏览器截图、校验和运行日志。输入输出均保留。Qwen/K2既有服务与API回归通过；本轮没有额外生成Qwen/K2新图片或H3视频。
- 2026-11-14已检查GitHub远程；当前分支无明确上游，未自动推送累计817个独立提交，已记录当日检查日期。

## 使用

打开正常工作台图片创作页，模型选择 MiniMax Image，建议从2K开始。现有可选模型不删除。主服务保持运行，后端由现有启动链路托管。

## 本地安装版更新（2026-11-14）

- 用户追加要求“应用更新到本地安装路径”。注册表、公共桌面快捷方式均指向 `G:/app/minimax/MiniMax-H3-Workbench.exe`，安装目录与主工作区一致；无需另行复制模型/作品/配置。
- 采用已发布0.4.169源码提交1fa37d72的桌面宿主、cloud-transport及内嵌资源，叠加本次当前图片创作页；隔离构建目录 `.tmp/local289-native`，保持0.4.169、不递增正式发布版本。
- Tauri release构建成功，6条原有未使用函数警告，无编译错误；图片页app.js/index.html/size-selectors.js与已验证本机源码哈希一致。
- 已覆盖实际安装EXE：11783680字节，PE版本0.4.169，SHA256 `6cfa0dcccfe6de2d2b2b3fd0e16ea834137f7459499ee72fea5bbeaac8c3a985`。原EXE备份 `outputs/minimax-image289/installed-before-0.4.169.exe`，SHA256 `23ca30f2e81f9a34a0275a34380d6b82887c6ead90b08399f04fea1599518b0f`。
- 实际运行了安装路径EXE，进程路径和desktop_started日志核验版本0.4.169；native窗口存在。computer-use自动窗口截图在重新启动/选择后仍报告 `window capture timed out`，所以不宣称已完成原生窗口可视验收。此前当前图片页真实浏览器生成及编辑验收记录继续有效。
- 未制作/发布线上安装器，未更改更新源，未重复下载模型或覆盖用户配置、输入输出。安装版更新完成。

## 启动状态与工作流入口补全（2026-11-14）

- 用户反馈每次启动均显示补齐依赖。根因是依赖检查与实际下载共用preparing_dependencies状态，页面又固定展示“第一步：补齐”。新增checking_dependencies，检查阶段显示“正在检查运行环境”，只有检测到缺失/损坏后才进入修复。同步后端就绪状态和桌面启动状态判断。
- 本机只读校验实际耗时10.81秒，changed=false，未调用下载或安装。运行环境已齐全；这次提示确属文案/状态误导，不是每次重新下载。
- 用户截图只有1张上传图，提示词引用图2。原校验正确拦截，但错误仅在按钮title里。现在按钮上方直接显示缺失素材说明；保留严格校验，补图2或改用图1后恢复可提交。
- 补齐MiniMaxImage模型家族、资源识别、三个资源条目和minimax-image-default内置图片工作流，支持设置页选择默认；编码器指向已有H3文件。模型识别和公共API目录/参数合同同步适配；工作流编辑固定6步CFG1。
- 新预设真实2K任务f95bf6536bb54ae19bcfe4ade1462319成功，图片4ff4989bc35a40f99b507fccdf7b16a5；证据outputs/minimax-image289/workflow-result.json。浏览器测试覆盖预设切换、缺失图2的可见错误、改回图1后按钮恢复；启动检查/修复文案各自验证。相关回归130项通过。
- 安装路径EXE再次构建成功，仍0.4.169，SHA256 `4f2bbb18d5065e297ca8547a4ff24b93284a41755135312adc1062a59e476577`。旧EXE移至outputs/minimax-image289/installed-before-ui-fixes.exe，修复版已写入G:/app/minimax/MiniMax-H3-Workbench.exe。
- 当前原生窗口PID83272保留运行，避免丢失用户未提交参考图。已异步询问保留窗口或立即重开，尚未收到选择，按保守方案保留。新内嵌页面在完整退出托盘并重开后生效；不宣称运行中的旧窗口已经热更新。用户当前仍可补充缺失图2解除旧页面按钮禁用。
- 没有修改用户提示词、当前参考图或默认图片工作流选择；未发布线上安装器、未push。

## 用户确认立即重开（2026-11-14）

- 用户回复“现在重开，之后重新添加参考图”。重开前Web队列与ComfyUI队列均为0，使用安装器既有归属核验脚本关闭本项目旧窗口/服务，报告remaining=[]。
- 已启动实际安装路径新EXE，PID35216，desktop_started版本0.4.169；SHA256仍为4f2bbb18d5065e297ca8547a4ff24b93284a41755135312adc1062a59e476577。旧窗口已退出，修复版不再等待重开。
- 原生无截图可访问性读取成功，确认图片页可用生成按钮；用户已有2张参考图并开始新的图片任务，未改动其输入或取消任务。
- 新进程启动本地Web服务PID78468；实际/api/image-studio/workflows返回minimax-image-default且ready=true，确认新MiniMax预设可用。
