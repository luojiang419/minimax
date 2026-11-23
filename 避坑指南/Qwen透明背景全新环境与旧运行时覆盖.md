# Qwen 透明背景：全新环境与旧运行时覆盖

## 本机能运行不代表完整依赖已分发

表现：已有开发环境能生成透明 PNG，清空新增 Python 包后，AutoModelForImageSegmentation 报缺少 kornia。

根因：BiRefNet 固定模型定义直接导入 `kornia.filters` 和 `einops`，它们不能只靠 timm/transformers 的发行版依赖推导出来。本机恰好装过其他功能依赖，掩盖漏包。仅声明 requirements 或验证模型文件存在均不充分。

解决：在 `scripts/build_h3_dependencies.py --background-only` 中明确模型直接依赖，再解析所有非 extra 依赖闭包；保留发行版元数据、许可证和逐文件哈希。当前 `20261017-background-2` 包含 33 包，复用运行时配套的 torch/torchvision，独立 CPU worker 加载，避免污染 H3。魔塔已发布版本不能覆盖，31 包的 background-1 不再由当前清单引用。

验证：`scripts/validate_qwen_background.py` 在全新目录真实下载依赖和四个模型文件，制造同大小损坏并恢复，再确认完整资源不触发下载。推理使用 `python -S`，只挂载配套 torch/torchvision 闭包及新下载依赖，禁止系统 site-packages 和 HF 在线缓存兜底。2026-10-17 实测 RGBA 512×512、Alpha 0–255；原 Key 的蒙版+透明 API 实测成功，最近创作/图库/作品管理均可查询。

## 旧辅助运行时携带旧 app/scripts/web

表现：新客户端首次补齐旧版辅助运行时，Python/FFmpeg 装好了，但旧安装器可能把新服务源码覆盖，Qwen API 或自动补齐入口消失。

根因：固定辅助运行时 0.4.66 并非纯 Python 包，安装器会复制当时的程序源文件，不能直接假设它只写 runtime/vendor。

解决：`source_restore.rs` 在安装前保存当前程序源文件，安装与恢复在同一次提权的 PowerShell 包装脚本内执行；即使安装器非零退出仍恢复，桌面端逐字节确认后才清理临时副本。恢复失败保留副本并停止后续使用。只保护明确的程序目录，不复制配置、密钥、图库或模型；新安装的 runtime/vendor 保持有效。升级包同时赋予背景模型和图库目录普通用户写入权限。

验证：Rust 三项测试覆盖旧源码覆盖、用户数据隔离、恢复失败保留副本及真实 PowerShell 包装脚本执行。模拟安装器实际写入旧 server.py 后返回 23，中文/单引号路径下当前 server.py 仍恢复成功；不实际运行大型旧辅助安装器或关闭用户工作台。
