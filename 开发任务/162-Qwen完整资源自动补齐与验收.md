[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen 完整资源自动补齐与验收

状态：全部开发、验收和魔塔正式发布完成，自动更新通道已指向 0.4.131。
下一步：用户在工作台“检查更新”安装 0.4.131，或使用魔塔公开安装包；本轮没有操作当前在用窗口或安装到本机。
TODO：无开发或发布遗留；本机当前在用旧窗口未由本次发布操作替换。
最近验证：74 项 pytest + 3 项 Rust 恢复测试通过；最终发布约束、构建凭据、Ruff 本次变更及 diff 检查通过。空目录公开补齐、同大小损坏恢复、完整资源零下载复用及最小环境推理成功；原 Key 的蒙版+透明 PNG API 实测成功。
Branch/Commit：`feat/qwen-auto-repair`，本文件所在发布提交，功能基线 `5141561`。
GitHub：2026-10-17 当日已检查，本轮仅本地提交，未推送。
阻塞/运行状态：自动审批以 blocked by policy 拒绝停止 PID 177980 并重启正式 Web 的命令；改用 7872 临时服务完成验收，已正常退出。正式 Web 177980、ComfyUI 173084、工作台 174036 保持运行。用户原有 126 文档、配置和图库等改动保留。


## 验收要求

- Qwen 基础生图、蒙版和透明背景涉及的模型/新增依赖均有可公开下载、固定内容并校验的魔塔资源。
- 透明背景所需 Python 包自动下载、逐文件校验并隔离加载，不要求用户手动 pip，不修改 H3 的 torch/CUDA。
- 模型/依赖首次缺失可补齐、损坏可恢复、已有完整资源复用；失败不把半成品当 ready。
- 后续升级包和离线运行时暂存携带完整清单、后处理入口与许可，构建/发布门禁覆盖新功能资源。
- 实际空资源演练、损坏恢复、透明 PNG 推理、相关回归和正式升级包构建成功；公开资源完整回下载验证。
- 仅发布本任务必需的独立依赖资源；不覆盖同版本安装包，不擅自更新 latest.json。

## 实施与证据

- BiRefNet 四个文件全部改为魔塔固定 revision，复用既有相同哈希文件，不重复上传大模型。
- 新增独立 CPU worker、完整依赖闭包构建（不打包/替换 torch、torchvision）、逐文件校验与损坏恢复；新增安装器、运行时暂存和发布门禁约束。
- Windows 锁在取得锁前写空文件可触发 PermissionError；改为直接锁定 EOF 以外字节，原并发用例及新增四线程首次补齐通过。
- 本机新隔离进程实测 RGBA 512×512，Alpha 0–255；49 项 unittest 回归通过。正式使用 pytest 补充运行函数式 API/Key 用例。
- 首次 background-1（31 包）已上传但没有应用使用它；严格 `-S` 最小环境发现模型直接导入 kornia。已改用新版本 background-2（33 包），不覆盖已发布目录。
- 首次真正空目录演练已完成依赖/四模型公开下载、同大小损坏修复与完整资源零下载复用；发现缺包后继续修复，尚未视为最终通过。

## 最终验收与交付

- 当前背景依赖 `20261017-background-2`：33 包、5728 个文件，ZIP 49,213,559 字节，SHA-256 `eeeb5c8c5b7dc39e33be50ecbd8a1505d158c7d75c089d2e6ad48e2d40c4a611`；已通过标准 `publish_h3_dependencies.ps1 -Feature qwen-background` 发布并匿名完整下载校验。复用既有魔塔 BiRefNet 固定 revision，无需重复上传模型；四文件均完整下载/哈希验证。
- `.tmp/qwen-auto-repair/fresh-validation-2/result.json`：无现成模型、新增依赖和 HF 缓存，真实下载 5 项资源；同大小破坏 timm 与 config.json 后恢复 2 项；完整资源复用不调用下载。`python -S` 只挂载基础 torch/vision 闭包及新补齐依赖，实际输出 RGBA 512×512、Alpha 0–255。
- `.tmp/qwen-auto-repair/live-api.json`：使用当前项目保存的原 SHIYING Key，在临时服务 `/qwen/v1/images/edits` 完成真实蒙版+透明请求。任务 `db5ffde615d344439f2b11de0e82dc82`、图片 `8cfd971f5bf4475ca095251dc22bd99b`；蒙版外 RGB 保持、Alpha 0–255，Key 图库/最近创作/作品管理均可查询。正式 7860 也能查询该任务及图片。未读取旧项目来完成本次调用，未重置任何真实 Key。
- `.tmp/qwen-auto-repair/all-resources-verified.json`：H3 `20261016-1`、Qwen 后端 `20261017-1`、背景 `20261017-background-2` 的公开清单/完整依赖包匹配；基础三份图片权重元数据 SHA-256/匿名 Range 校验通过，真实生成前本地权重也按清单校验。本轮没有为验证再完整下载约 16 GB 的基础权重。
- `source_restore.rs`：单次提权中安装并恢复当前 app/scripts/web 等源码，普通用户安装到 Program Files 时也能恢复；安装失败仍恢复，恢复失败保留副本，配置/Key/图库/模型不进入快照。模拟旧安装器实际覆盖 server.py 并返回 23，在含中文/单引号路径下恢复成功。未实际重装大型旧辅助运行时。
- 新增背景模型/图库目录普通用户写入权限；背景清单、worker、许可及 requirements 均由升级包/全运行时暂存携带。构建凭据同时绑定引导文件、安装脚本和关键 Rust 源码，禁止构建后悄悄替换。
- 最终标准构建成功（1m59s），安装包 6,019,204 字节，SHA-256 `030f31c73059916cf4c54d62a5bd36aec53f0f203956156e126dee05bd8dd05d`；`.tmp/qwen-auto-repair/final-build-verified.json` 与公开资源验证的所有关键源文件哈希一致。没有夹带大型模型/Python/依赖 ZIP，没有覆盖已发布同版本安装包，也没有修改远端应用更新通道。
- 复用经验记录于 `避坑指南/Qwen透明背景全新环境与旧运行时覆盖.md`。

## 0.4.131 正式发布

用户明确要求发布魔塔。公开 latest 仍为 0.4.130，大小 5,079,601 字节、SHA-256 c61e0aa3f671bdbe2b59b21e8317ad73ee01deeb9b24f30a65f3df4fa712cabc，与本次包不同；因此升为 0.4.131，不覆盖已发布的 0.4.130。应用版本变更不改变依赖内容，复用 H3、Qwen、背景依赖现有版本。

发布结果：2026-10-17 16:54（Asia/Shanghai）通过 `scripts/installer/publish_modelscope_update.ps1` 发布 0.4.131。构建用时 2m17s，安装包 6,019,087 字节，SHA-256 `362b23561927be92f52be8de0d4bbd01a0878fdf5ccc5251e8c7286e4ba18ca9`。

- 发布前重新检查原通道为 0.4.130、0.4.131 目录为空，旧版本没有覆盖。
- 标准发布门禁完成 H3/Qwen/透明背景的既有依赖和模型公开校验；先安装包、完整回下载验证，最后更新 `updates/latest.json`。
- 普通及带防缓存查询的公开 latest 与本地清单完全一致，匿名 Range 206 正常；完整回下载大小/SHA-256 匹配。证据：`release/workbench-0.4.131/public-installer-verification.json`、`public-channel-verification.json`、`h3-build-receipt.json`。
- 下载： https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.131/MiniMax-H3-Workbench-Setup-0.4.131.exe
- 发布时修复 `publish_modelscope_update.ps1` 缺少 UTF-8 BOM 导致 Windows PowerShell 5 中文字符串解析失败的问题；只补编码标记，保留标准发布逻辑。此前失败发生在解析阶段，没有上传安装包或更新通道；补标记后完整流程成功。
