# 367 局域网完整 Lite 客户端

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：Lite 0.4.201 超分识别修复已公开发布，真实服务器联调与包内检查通过。
- 下一步：用户在 Lite 点击“检查更新”升级，或覆盖安装 0.4.201；服务器无需变更。
- TODO：本轮无实现遗留；实际 GPU 模型推理与跨物理机器部署验证未执行。
- 最近验证：20 项 Node 检查、17 项后端回归通过；独立服务器进程完成 PNG 分镜、H.264 白模和 QuickJS 执行。完整真实桌面联调（源码资源迭代检查）42.10 秒通过，覆盖 5 个底部页面、片场、图片/视频归档、保存目录、无客户端编码器的服务器检测/转码。
- 分支：`feat/lan-lite`；隔离工作区：`F:/app/minimax/.tmp/lan-lite/source`。
- 基线：`af04e594`，包含累计 0.4.200；原工作区用户改动始终保留。
- Git：当天同步标记为 2026-11-30，本轮只本地提交，不推送。
- 阻塞：无；未执行真实 GPU 模型推理和跨物理机器验收。

## 用户确认的最终范围

1. 保留完整版全部底部导航与页面：概览、图片创作、视频创作、作品管理、设置，以及影视工具箱和原有克隆/片场功能。连接服务器后按原有创作方式使用。
2. 客户端不包含 Python、ComfyUI、模型或 FFmpeg；模型生成、助手、裁切转码、镜头检测、对比导出、片场分镜/白模渲染及场景程序执行使用服务器。
3. 客户端不显示本机 AI 助手、API 和生成环境配置；使用服务器配置。原生只承担通信、文件保存、目录选择和应用偏好。
4. 名称统一为 `MiniMax Lite`，删除显示名称中的 Studio。为兼容已有数据，应用标识和 `%LOCALAPPDATA%/MiniMax Studio Lite` 目录保持原样。
5. 作品保存页有“选择文件夹”“打开目录”“保存位置”。选目录后自动保存，也支持手动输入；自动归档、手动下载和导出统一使用选定的本机目录。取消选择保持原路径。

## 实现

- `desktop-workbench/scripts/build-lite.mjs` 直接复用完整 `src/` 页面，不再使用错误的三页简化界面。Lite 原生入口不注册本机服务启动/安装/计算命令。
- `desktop-workbench/lite/bridge.js` 对完整工作台提供服务器桥接；完整窗口标题、左上角、安装器和快捷方式均使用 MiniMax Lite。HTTP 嵌入页同样接入服务器处理客户端。
- `app/lite_client_api.py` 提供服务端转码、快/精准镜头检测、对比和片场任务；`scripts/lite_scene_worker.py` 用服务器独立浏览器进程渲染与执行程序，私有 Playwright 依赖放在 `runtime/lite-render`，不替换原 H3 Python 快照。
- AI 片场使用单独的 `lite-workbench.js`，保留原固定依赖及校验。不能直接改写魔塔快照内的标准 workbench.js，否则创作资源补齐程序会恢复旧版本。处理记录见 `避坑指南/Lite片场独立入口避免资源回退.md`。
- 作品库合并服务器作品和本机归档，避免服务器确认清理后本机作品不可见。图片批次汇总不会误按视频再次下载；任务按稳定服务器 ID 归档，代理端口变化不重复保存。
- `pick_works_directory` 打开原生目录选择器；本机 LAN 存储配置与下载设置同步。全局下载路径选择和快捷打开目录也使用同一配置。
- 浏览器资源按桌面唯一源重新同步，包含 Lite 新资产，原有版本/副本差异只在隔离分支生成，主工作区不受影响。

## 验证与交付边界

- Python 测试使用隔离 LAN 服务器，生成执行器只复制 CPU 样片；FFmpeg、镜头检测、服务器 Edge 渲染和 QuickJS 执行均实际运行。未调用付费服务或真实模型，不连接实际算力账号。
- `tests/test_lite_native.py` 用真实 Tauri/WebView2、Rust HTTP 和原生文件归档联调。测试配置只增加 CDP 端口；生产配置不含调试端口。
- 服务器需应用配套适配包并运行 `scripts/setup_lite_render.py`，随后按原完整工作台入口启动，继续执行既有依赖检查。客户端无需安装服务器依赖。
- 不覆盖完整版、不公开发布、不修改正式版本号或累计发布状态。

## 已作废的初版

`a6de1f0c` / `43ac23b5` 的三页 Lite 曾交付到 `release/lite`，用户已明确否定。后续交付以完整工作台适配实现为准；旧包保留到临时归档，不作为本轮验收结果。

## 最终验收

- 正式 Release 构建通过，测试端口不进入生产配置。程序文件属性、包内启动窗口和前端左上角名称均为 MiniMax Lite。
- 真实 Tauri/WebView2/Rust 客户端整包联调通过（40.23 秒），没有替换源码资源：5 个底部页面、片场入口、原生服务命令不可调用、作品目录按钮、目录持久化、批量归档目录、图片/视频自动本机保存、作品库本地结果、服务端检测/裁切（禁用客户端 VideoEncoder/VideoDecoder）。
- 目录输入保存后，原生下载设置与 LAN 存储配置一致；普通作品及批次实际落入选择的本机目录。选择文件夹使用原生 RFD 对话框，取消不修改路径；本轮自动联调验证了按钮和目录保存链路，未自动操作系统目录选择对话框。
- 20 项 Node LAN/归档检查通过；新增图片批次不按视频重复归档后 13 项归档检查通过；5 项批量助手检查通过。批量 Node 用例原先缺少 window，在未修改主工作区复现同样失败后，为测试补齐浏览器上下文，没有给产品添加环境兜底。
- 17 项 Python 辅助处理/浏览器 API/片场回归通过。服务端隔离进程调整后，4 项实际媒体/场景检查再次通过（14.30 秒），包含 PNG、H.264、QuickJS 与参考视频处理。
- 浏览器资源同步、相关完整 manifest、JS/Python 语法和 Git diff 检查通过。
- 实际安装器解包只有 Lite EXE 与说明，EXE 与构建产物逐字节相同；服务器适配包 317 项载荷全部 SHA 校验通过，不含 config、模型、ComfyUI 或 Python 运行时。
- 客户端 EXE：19,021,824 字节，SHA-256 `c90f23c4babb4d9cceebd94c95b031a9b75f75d78b79569eb4f07b335b26dfb9`。
- 安装器：14,407,089 字节，SHA-256 `5b1a3498dafdb763a3eb1366c995a864338d6ad6f216db2677e03d8c627bab49`。
- 服务器适配 ZIP：16,669,666 字节，SHA-256 `55426e9d36977ecf32c4dc6bb4a95905835c39aa0ce990e2423b43e77f6e3edd`。
- 交付目录 `F:/app/minimax/release/lite/`；截图与联调结果 `F:/app/minimax/.tmp/lan-lite/final-native-verification3/`；安装包解包 `F:/app/minimax/.tmp/lan-lite/full-final-unpacked2/`。
- 旧三页包已移至 `F:/app/minimax/.tmp/lan-lite/rejected-three-page-delivery/`；未覆盖原工作台、未公开发布、未推送。

- 最终功能源码提交：`079f3b59dfbdd540f350ff532b5b1ddac46a5660`；构建凭据 `F:/app/minimax/release/lite/lite-build-receipt.json`。后续记录提交不改变此功能源码点。
- 最后复核覆盖裁切保持源尺寸/帧率、服务端辅助处理较长等待时限和生成 GLSL 文本规范化；正式客户端已重新构建并再次解包核对。

## 192.168.0.90 发现问题

- 本机实际服务器 IP 为 192.168.0.24，7860/47864 监听 0.0.0.0；角色已启用，队列为空。本机防火墙三个配置均关闭，不需要修改防火墙规则。
- 192.168.0.90 ICMP 可达（7～12ms），以太网邻居 MAC 可读取；以太网接口能抓到本机服务器 239.255.77.63:47863 的发现报文。
- Lite 连接遮罩仅首次读取发现列表，无自动刷新，启动早于广播时一直显示空列表。现有发现只在默认网卡加入组播，多网卡/VPN 接收接口也需明确覆盖。
- 本机服务 bootstrap 未返回 liteClientVersion，说明上一轮服务器适配包尚未在当前运行目录应用；在修复发现后还需补齐本机服务端适配，保留现有配置和未提交 Web 改动。

- 用户已确认 192.168.0.90 浏览器可读取 `http://192.168.0.24:47864/api/lan/info`，基础 HTTP 连接正常。
- 实机排查发现多网卡广播产生的 Windows UDP 10052 会使接收线程退出；发现套接字按 [Microsoft Winsock IOCTL 说明](https://learn.microsoft.com/en-us/windows/win32/winsock/winsock-ioctls) 配置，避免把发现广播的 ICMP 反馈当作整个接收器断线。
- py-spy 实机线程栈定位到接收报文反复调用 `info → psutil.net_if_addrs`，自身多网卡报文积压；改为复用当前广播身份/状态快照。真实本机无组播订阅的 UDP 查询已收到 `192.168.0.24 / 主机 / server_enabled=true / 47864` 单播回复。
- 本机仅同步相关服务器适配文件，备份 `F:/app/minimax/backup/v068/`，原有 Web 改动不覆盖；服务器私有渲染依赖已装入 `runtime/lite-render`，原 H3 Python 不变。空队列下重启 Web 服务加载修复，角色与配置保持原样。
- 原生配置的读取、修改、写入调整为同一临界区；广播触发的服务器地址更新不再覆盖同时保存的路径或连接设置。

### 发现修复验收与本机部署

- Python 发现专项 4 项通过：全部有效网卡、现代/旧版客户端查询的单播回复、接收报文不重复计算本机状态。
- Windows 原生网卡 2 项、客户端配置 3 项通过；并发配置更新保留各字段。原有 5 进程 Native LAN/HTTP/助手分配/任务归档/1440与390px界面联调通过（42.24 秒）；测试显式绕过开发机 HTTP 代理。
- 真实 WebView2 专项通过（13.04 秒）：客户端先打开且没有服务器，随后开启服务器，不点击刷新即可出现服务器，点选后正常进入完整工作台，5 个底部页面保留。
- 本机服务器当前 `192.168.0.24:47864`，`server_enabled=true`，bootstrap `liteClientVersion=1`，发现线程错误为空。无组播订阅的真实 UDP 查询已多次得到单播回复；原访问码、设备 ID、作品与用户配置未重置。
- 只在空队列下重启本机 Web 服务，未替换完整版桌面 EXE。服务端同步前的相关源码在 `backup/v068`，原有用户 Web 改动未覆盖；新服务端适配包增加 lan_config.py，共 318 项校验文件。
- 输出 `release/lite/lan-download/MiniMax-Lite-Setup-0.4.200-LAN-Fix.exe`，与标准修复安装器字节相同。客户端仍无 Python/ComfyUI/模型，正式版本保持 0.4.200，未公开发布或推送。
- 192.168.0.90 真实安装后的最终结果待用户确认；HTTP 可达性已经由用户确认。必要时可手动填写 `http://192.168.0.24:47864` 和原服务器访问码连接。

- 发现修复 EXE：19,023,872 字节，SHA-256 `baa85c00ea477a2ed3386e790fae9703c53e657131c0360c6094b2dcb884792e`。
- 发现修复安装器：14,409,249 字节，SHA-256 `a5999ba7b3d081ec4485c9929f2a5129dcf8c5b8e78af4dab43b5026cd2dec3b`。
- 新服务端适配包：16,672,717 字节，SHA-256 `42e9261643ac106fc8c697166f8d483df6cc2fb24e5cc11ad2016751e6be8a6a`。

- 发现修复源码提交：`b65fb31535af340536ef2535847f114b284c84b5`，构建凭据已更新至同一 `release/lite/lite-build-receipt.json`；正式包解包哈希及 318 项服务端文件校验通过。

## 服务器卡片展示

- 用户要求发现窗口使用卡片，突出名称、在线状态、地址和选择状态。保持现有发现、访问码连接及手动地址功能。
- 按稳定设备 ID 更新卡片，自动刷新时保留卡片与焦点；选中后填入地址，手动改地址取消卡片选中。

- 卡片视觉与交互检查通过（1280/390px）：单台、多台和空列表，点击填址/访问码聚焦，自动刷新后焦点及选中保持，手动改地址取消选中；无横向溢出或页面脚本异常。截图在 `.tmp/lan-lite/server-card-preview/`。

- 卡片使用图标、名称、在线/忙闲状态、独立地址行与选中高亮。按设备 ID 复用 DOM，服务器自动刷新不再重建正在操作的卡片。
- 新安装器 `release/lite/lan-download/MiniMax-Lite-Setup-0.4.200-Server-Cards.exe`，14,409,878 字节，SHA-256 `1b0917e4da9c7f21562351ec5ae3a689d12b4918e06584301f18973ea4bbdf85`。
- 新 EXE 19,023,872 字节，SHA-256 `72ebffcb45dcda51050d2001442b0f9ee9dc7afa3c52707797a2ba6c008c40a0`；Release 构建与实际安装器解包逐字节核对通过。服务端和发现协议未修改，无需重装服务器适配。

- 服务器卡片源码提交：`dd528e216059e9adc3020445ae6fa1ea37aaa893`；`lite-build-receipt.json` 已更新。本轮仅本地提交，未推送。

- 新要求：小卡片，桌面一行三张；缩小内边距、图标和字号，单台服务器也只占一列。窄屏按两列/一列排布。

- 紧凑卡片检查通过：1280px 桌面每行三张、单卡约 211×114 CSS px；560px 两列、390px 一列，单台不撑满桌面网格，无横向溢出。预览 `.tmp/lan-lite/server-card-preview/compact-three.png`。

- 紧凑版源码 `da31864bd34ea6d2d40c2d8695113a4c99120db5`；安装器 14,410,795 字节，SHA-256 `121d837f8fa7b0bcddcbc7444cc9b630600f2aa9d4f811b4b53cd210297f658b`。交付 `release/lite/lan-download/MiniMax-Lite-Setup-0.4.200-Compact-Cards.exe`，已实际解包核对 EXE 字节一致。

- 最新界面调整：连接弹窗增加独立底部操作区，两个按钮右对齐；连接错误信息放在按钮上方，按钮顺序与功能保持。

- 1280/390px 已实际检查操作区：右边缘与地址输入框对齐、底部保持弹窗内边距、按钮顺序不变、错误信息位于操作区上方，无横向溢出。预览 `.tmp/lan-lite/server-card-preview/actions-right-1280.png`。

- 右下角按钮源码 `bac66ed30c257beee0c9a22651ca50c39f0ea340`；交付 `release/lite/lan-download/MiniMax-Lite-Setup-0.4.200-Right-Actions.exe`，14,411,149 字节，SHA-256 `e447fde55124c8352554d114c2f34a378e7f224de08294dd83e8960a6b07d150`，解包 EXE 与构建产物一致。

- 用户安装规则：优先 `D:/Program Files/MiniMax Lite`，D 缺失但有其他本地固定盘时使用该盘 Program Files；只有 C 盘时使用 Public/Programs/MiniMax Lite。保持最低权限安装、显示目录选择页，不沿用旧默认目录覆盖新规则。

- 安装路径生产代码探针验证通过：CD→D、CEFG→E、CF→F、仅 C→Public/Programs；实机默认 `D:/Program Files/MiniMax Lite`，Inno 非管理员模式通过。目录页保持可选，禁用旧目录默认覆盖；未执行实际安装或移动现有用户文件。
- 新安装器 `release/lite/lan-download/MiniMax-Lite-Setup-0.4.200-D-Drive.exe`，14,411,734 字节，SHA-256 `bdbbc5e3f7d5c5db31ce184c7bead66c94f174633eff1194368703382ea87bb4`；包内 EXE 与原客户端一致。

## Lite 魔塔更新源（2026-11-30）

- 通道：`updates/lite/latest.json`；安装器：`updates/lite/releases/<version>/MiniMax-Lite-Setup-<version>.exe`，使用现有 `jiangjiang419/minimaxh3` 仓库。
- 复用完整工作台的更新策略、下载校验及独立更新会话；缓存与设置使用 Lite 独立目录。Lite 更新不操作服务器进程，不要求本地 Python，按原目录覆盖并重启客户端。
- 保持正式版本 0.4.200；本次完成更新接入及分发构建，公开发布状态按实际验证结果记录。

- 更新模块验证：Lite 14 项 Rust、完整版 13 项 Rust、更新弹窗 4 项浏览器、局域网 7 项 Node 检查通过；继续正式构建与实际包内客户端验收。
- 后续 Lite 新功能从本分支累计开发，提升 Lite 版本后运行 `scripts/installer/build_lite.ps1`，包内验收后运行 `scripts/installer/publish_lite.ps1 -OutputPath <目录>`；先公开回下载核验安装器，再更新 Lite 索引。不要更新完整版 `updates/latest.json`，不覆盖已发布版本路径。

- Lite 构建监听 `lite-dist` 全量资源变化，确保只改 Lite 桥接或界面时也会重新嵌入资源。后续版本需同步 `package.json`、`Cargo.toml` 和 `tauri.lite.conf.json`，再构建发布。

### 更新接入交付结果

- 功能提交 `f2a0de0f`，构建监听与联调定位修正 `18786f85`；分支 `feat/lan-lite`，仅本地提交，未推送 GitHub。
- 正式交付：`F:/app/minimax/release/lite-modelscope-0.4.200/MiniMax-Lite-Setup-0.4.200.exe`，14,466,828 字节，SHA-256 `799353c73300eedcf2efe2977be88ca81b285a4ced575e56df49a4ac848561f3`。
- 已按 `publish_lite.ps1` 上传安装器、匿名全量回下载校验，再公开 `updates/lite/latest.json`；普通请求与无缓存请求一致。发布状态记录 `scripts/lite-release-state.json`；完整版更新索引保持原样。
- 实际安装器已解包，EXE SHA-256 `ac9216fba8adbc99ac6914761e16455eb3b2087210b6f9dc028945661e423601` 与构建产物一致。真实正式版窗口通过 GUI 检查，未连接服务器时自动从公开 Lite 源返回“已是最新版本”。
- Lite 14 项及完整版 13 项 Rust、4 项更新弹窗浏览器、7 项 Node 检查通过；带测试 CDP 配置的真实原生完整流程 49.20 秒通过，含新增更新策略与设置检查；236 项嵌入网页哈希与构建凭据一致。
- 首次直接对正式包运行 CDP 联调因正式 WebView 不开放测试端口超时，未进入业务断言；改用仅增加端口的测试配置后通过。生产包未添加调试端口，生产界面另以 Computer Use 实测。
- 实际正式客户端 EXE 的独立更新会话通过隔离 Inno 测试安装器完成等待退出、指定目录覆盖、自动重启和用户文件保留；模拟更新版本 99.0.0，写入真实 0.4.200 客户端。未执行正式分发安装器的真实跨版本覆盖安装，不将此项描述为完整生产升级验收。
- 旧版无更新入口，需手动覆盖安装一次本版；新功能使用更高版本发布。现有正式版本号保持不变，客户端仍不携带 Python/ComfyUI/模型。
- 正式包验证窗口在用户开始操作后保留，未结束该客户端进程；测试服务器及其他自动化联调进程已退出。无本轮实现遗留，真实 GPU 推理和跨机器部署边界沿用前文。

## 服务器已有超分结果显示修复

- 证据：本机 API 能列出 86 个超分成片，但任务历史的 `upscale` 为空。Lite 不能读取服务器桌面的 localStorage；需从服务器成片列表关联原始任务。作品卡片同时标注原片已有超分及独立超分成片。

### 0.4.201 验证与发布

- 修复源码 `64835047`：Lite 从服务器分页读取已有超分成片并关联任务，不依赖服务器浏览器的 localStorage；原片标注“已有超分”，超分成片标注具体引擎和倍率。
- 真实服务器只读联调通过：任务页原片/超分按钮正确，点击超分切换到已有 DLSS 视频地址；作品页首屏 10 个相关角标；超分筛选显示 86 个成片，页面无脚本异常。截图 `.tmp/lan-lite/upscale-live-verification/tasks.png`、`works.png`。未提交新生成或超分任务，未改动服务器源码与用户作品。
- 9 项 Node 回归通过；原生完整流程 44.45 秒通过；237 项原生嵌入网页哈希与构建凭据一致；浏览器资源同步检查通过。
- 实际安装包已解包，程序哈希与构建产物一致；实际包内正式版启动、连接服务器及公开版本检查通过。功能自动化使用仅增加 CDP 端口的测试构建；未执行正式安装器真实跨版本覆盖安装。
- 交付 `F:/app/minimax/release/lite-modelscope-0.4.201/MiniMax-Lite-Setup-0.4.201.exe`，14,465,668 字节，SHA-256 `986a88ad12f1353fe5c6b11d9666503de8a6ddee3f11659ee52099fabdcbba80`。
- 已上传版本独立目录并匿名全量回下载校验，随后更新 Lite 索引；普通/无缓存索引均为 0.4.201。状态文件 `scripts/lite-release-state.json` 保留上一公开版本来源。完整版通道未修改。
- 本轮测试客户端均已退出，原工作台 PID 636488 未动；仅本地 Git 提交，未推送 GitHub。无本轮实现遗留。
