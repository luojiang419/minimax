# Windows 离线安装包

状态：已完成
当前阶段：安装包、校验清单与验证记录已交付
最后更新：2026-09-13
当前 branch：feat/windows-offline-installer
实现 commit：5f8fcc9（已推送）；基线 commit：f0373d4

## 当前状态

完整离线包已生成，2026-09-13 的完整安装、快捷方式、独立运行时/GPU、Web/ComfyUI/H3 节点与卸载保留数据验证全部通过。修订后的 VCInstalled 已实际跳过兼容运行库，本次安装/卸载退出码均为 0、不要求重启。测试副本已卸载并清理，正式安装包位于 E:\软件\MiniMax-H3-0.4.1-离线安装包，总计 45 个文件、77,333,349,100 字节（72.02 GiB）。其中一个 Setup.exe、39 个 .bin 分卷；SHA256SUMS.txt 覆盖其余全部 44 个文件，清单覆盖及安装程序摘要复核通过。

## 下一步

当前任务已完成。用户可分发整个安装包目录，不能只发送 Setup.exe；后续功能调整时重新构建和验证。

## 当前 TODO

- [x] 独立运行环境与控制面板适配
- [x] 自选目录、SSD 提示、桌面快捷方式与运行库安装
- [x] 最终修订版安装包编译
- [x] 安装验证、文档与 Git 提交推送

## 最近验证状态

### 2026-09-13 最终版

- 控制面板 0.4.1 release 构建成功。
- 完整安装到 G:\app\minimax\.tmp\安装验证 MiniMax H3-20260913：退出码 0；兼容 VC++ 被跳过；不要求重启。
- 桌面快捷方式 Target/WorkingDirectory 正确；数据目录普通用户具备 Modify 权限。
- 实际向导控件检查：目录编辑框、“浏览”按钮与指定 SSD 提示存在；截图接口不受本环境支持，未做截图版式验收。
- 独立 Python -I 自检、GPU 运算、8 个模型大小核对通过；WEB_API_OK、COMFY_BACKEND_OK，H3 节点检查通过。
- 卸载退出码 0，模型与快捷方式移除，作品和输入测试文件保留。
- E 盘同盘测试安装因 I/O 过慢中止，未完成副本已移入回收站；成功验证改用 G 盘，日志位于 .tmp/installer-install-G-20260913.log。
- 正式输出目录附带 验证记录.txt；此次未做跨机器验证、完整视频生成和代码签名。
- SHA256 清单已完整生成，覆盖 44 个交付文件；安装程序摘要再次比对一致。
- 源码和安装器实现已提交为 5f8fcc9 并推送至 origin/feat/windows-offline-installer。

### 2026-09-11 历史验证与恢复

- Git 初始工作区干净；原分支 fix/web-playback-background-refresh。
- E 盘可用约 200 GiB，G 盘可用约 118 GiB。
- cargo test：6 项通过；Tauri 0.4.1 release 构建成功。
- 独立 Python -I 自检：PyTorch 2.11.0+cu128、Triton 3.6.0、SageAttention、FFmpeg/FFprobe 导入与 GPU 运算通过。
- 清除开发机 CUDA/MSVC/Python 环境后，新缓存下 Triton TinyCC JIT 运算通过。
- Python 107 项回归测试：默认设置隔离后全部通过。首次直接执行受本机 naughtytimes_standard 个人配置影响出现 6 项失败；未改产品逻辑或个人配置。
- Microsoft VC++ 与 WebView2 安装程序 Authenticode 签名均有效。
- 完整 Inno Setup 编译成功，全部 39 个分卷与 Setup.exe 的 SHA256 已生成。
- 已安装运行时在中文空格路径下，清空 JIT 缓存后 TinyCC GPU 运算再次通过。
- 桌面快捷方式已实际创建，Target/WorkingDirectory 均正确指向测试安装目录。
- scripts/installer/verify_services.py：WEB_API_OK / COMFY_BACKEND_OK，独立端口 17860/18188 的 Web、ComfyUI、必需 H3 节点和模型识别通过，测试进程已退出。
- 首轮安装文件展开成功，但 VC++ 14.51 升级触发进程关闭与重启要求，未取得安装器最终退出码；最终修订版增加兼容版本检测，待升级安装验证。
- 用户叫停后测试卸载退出码 0，日志确认卸载成功、不需要重启；原 release/MiniMax-H3-Control.exe 进程保持运行。
- 首轮测试触发的 VC++ 附加组件已完成补装：MSI 成功状态 0，进程返回 3010（需要重启）。未执行系统重启。此重启要求来自运行库更新，与测试副本卸载无关。
- 首次 Inno 编译失败：系统 ChineseSimplified.isl 实际为 HTML 404 页面；已改为项目内官方语言文件。

## 任务目标

交付离线 Windows x64 安装程序，集成控制面板和本地服务，支持手动选择安装路径，显示“模型文件很大，建议安装在容量足够的固态硬盘”，安装后自动创建桌面快捷方式。

## 技术方案

- 复制本机匹配的完整 Python 3.12 运行时并合并已验证依赖，保留 JIT 所需头文件和导入库；不分发开发机虚拟环境路径。
- 控制面板优先使用 runtime/python/python.exe，并为子进程添加内置 FFmpeg 路径，开发模式保留原回退。
- 全部模型直接作为编译输入，避免在暂存目录复制约 68 GiB 模型。
- 安装运行文件与模型；为 config、logs、outputs 和 ComfyUI input 设置普通用户写权限。卸载保留生成数据。
- 内置 WebView2 与 VC++ 离线安装程序，保留第三方许可与依赖版本清单。
- 每个分卷在约 2GB 以内；模型不做高成本压缩。安装包与数据分卷需共同分发。

## 文件 / 模块清单

- control-panel/src-tauri/src/main.rs、版本配置
- scripts/start_web.ps1
- scripts/installer/：安装脚本、暂存工具、验证工具与说明
- 开发任务/011-Windows离线安装包.md

## 验收标准

- 安装文件实际存在于 E:\软件。
- 安装器编译通过；自选目录、中文提示、快捷方式配置生效。
- 独立 Python 不依赖原 Python 路径，核心依赖与 GPU 检测可运行。
- 新目录安装后本地 Web API 可启动；明确区分本机验证与干净电脑验证。
- 不包含私人输入、生成作品、数据库、日志或密钥。

## 已知问题

干净 Windows/GPU 电脑尚不可用，不能将本机迁移测试等同于完整硬件兼容验证。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]

读取本文件，检查 Git 和输出目录，从“下一步”继续；不重复构建已验证完成的大文件。
