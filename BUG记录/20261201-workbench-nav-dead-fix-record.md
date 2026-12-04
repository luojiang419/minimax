# MiniMax H3 工作台「导航栏与全部按钮点击失效」修复记录

| 项目 | 内容 |
| --- | --- |
| 记录编号 | FIX-20261201-MMH3-001 |
| 故障组件 | `MiniMax-H3-Workbench.exe` v0.4.203（Tauri 桌面工作台） + Web 工作台（`web/studio/`） |
| 故障等级 | 阻塞（全部 UI 不可交互，服务无法启动） |
| 故障类型 | 前端 JavaScript 初始化顺序错误（TDZ / ReferenceError） |
| 修复状态 | **已修复**：Web 工作台永久修复；当前已安装桌面版通过持久状态复位恢复可用（代码修复需随下一次桌面构建带入） |
| 记录时间 | 2026-12-01 17:41 ～ 18:15（UTC+08:00） |
| 环境快照 | 2026-12-01 18:09（UTC+08:00） |
| 修复执行 | DSH 编码智能体（本机远程诊断 + 本机文件修改） |
| 应用当前状态 | 桌面工作台运行中（PID 32664），Python 服务运行中（PID 11088，`0.0.0.0:7860`），UI 功能正常 |

> 本记录随附：原始文件备份、修复 diff、复现/诊断脚本、修复前后截图，均存放于
> [`docs/diagnostics-20261201/`](./diagnostics-20261201/)，可离线复现与回滚。

---

## 1. 摘要（TL;DR）

用户反馈 MiniMax 工作台（桌面版与网页版）打开后**导航栏和所有按钮都点不动**。经 WebView2 远程调试拿到前端异常栈，定位为初始化顺序导致的 TDZ 错误：

```
Uncaught ReferenceError: Cannot access 'generationVideoPicker' before initialization
```

`web/studio/demo-runtime.js` 在模块顶层初始化时先调用 `installVideoIntervals()`，而 `IntervalEditor` 构造函数会**同步**触发 `onUpdate` 回调 → `syncVideoGenerationButton()` → 访问尚未初始化的 `const generationVideoPicker`（声明在 300 多行之后）。异常发生后**模块顶层代码在 4694 行中断**，后面的 `bindInterface()`（绑定底部导航）、服务启动入口、各类按钮绑定全部没有执行 → 整个 UI 只是"静态渲染"，所有点击无效；桌面版的 Python 服务也因此从未被拉起。

触发条件：用户此前使用过"进阶编辑"分段模式，该偏好持久化在 WebView2 localStorage（`minimax.editor-mode.v1.video = "advanced"`），下次启动时 `IntervalEditor.enabled = true`，于是首次 `onUpdate` 必然访问未初始化的 `generationVideoPicker`。**全新用户/新浏览器 profile 不触发**，这就是常规冒烟测试未发现的原因。

修复：把 `generationVideoPicker` 改为先 `let` 声明（late-bound）、初始化前用可选链守卫、原位置赋值，并同步更新 `web/studio/manifest.json` 的资源哈希（使浏览器/局域网客户端的 `asset_prefix` 缓存失效）。Web 工作台修复后永久生效；桌面版 0.4.203 的前端是打包进 exe 的旧构建，无法在磁盘上替换，本次通过 WebView2 调试协议把导致崩溃的持久化偏好复位，桌面版立即可用。

---

## 2. 电脑硬件信息

> 采集方式：PowerShell `Get-CimInstance` + `nvidia-smi`，采集时间 2026-12-01 18:09。

### 2.1 主机 / 主板 / BIOS

| 项目 | 值 |
| --- | --- |
| 主机厂商 / 型号 | ASUS / `System Product Name`（自组装机） |
| 主板 | ASUSTeK COMPUTER INC. `PRIME Z790-P`（Rev 1.xx） |
| BIOS | 版本 `1656`，发布日期 2024-04-18 |
| 系统架构 | x64-based PC |
| 主机名 | `DESKTOP-5P7DF10` |

### 2.2 CPU

| 项目 | 值 |
| --- | --- |
| 型号 | Intel(R) Core(TM) i9-14900KF |
| 核心 / 线程 | 24 核 / 32 线程（LGA1700，8 P-core + 16 E-core） |
| 标称主频 | 3200 MHz |
| L2 / L3 缓存 | 16 MB / 36 MB |

### 2.3 内存

| 项目 | 值 |
| --- | --- |
| 总容量 | 63.82 GB（64 GB） |
| 内存条 | 2 × 32 GB KingBank DDR5-6400，双通道（BANK0 Controller0-DIMM1 / Controller1-DIMM1） |
| 实际运行频率 | 6400 MT/s |

### 2.4 GPU（生成任务相关）

| 项目 | 值 |
| --- | --- |
| 型号 | NVIDIA GeForce RTX 4060 Ti（WDDM，PCIe `00000000:01:00.0`） |
| 显存 | 16380 MiB ≈ 16 GB（`nvidia-smi` 读数；工作台配置 `vram_gb: 16.0`） |
| 显卡驱动 | `621.24`（KMD 621.24），驱动日期 2026-11-07 |
| CUDA UMD | 13.5 |
| 功率上限 | 165 W（诊断时空闲 13 W / 32 ℃ / 显存占用 1287 MiB） |
| 其他显示适配器 | ToDesk Virtual Display Adapter（远程控制虚拟显示器，驱动 16.44.2.509） |

### 2.5 磁盘与显示

| 项目 | 值 |
| --- | --- |
| 系统盘 C: | NVMe WD_BLACK SN850X 1000GB，NTFS，931.1 GB，可用 629.3 GB |
| 软件盘 D:（本应用安装位置） | NVMe Fanxiang S790E 2TB，NTFS，1863 GB，可用 755.2 GB |
| 存储盘 E: | WDC WD20PURX-64P6ZY0 2TB，NTFS，1863 GB，可用 173.9 GB |
| 分辨率 / 刷新率 | 2560 × 1440 @ 239 Hz |

### 2.6 网络

| 项目 | 值 |
| --- | --- |
| 有线网卡 | Realtek Gaming 2.5GbE Family Controller |
| IPv4 / MAC / 网关 | 192.168.3.21 / `CC:28:AA:34:E5:FD` / 192.168.3.1 |
| 虚拟网卡 | TAP-Windows Adapter V9（26.26.26.1，VPN 用） |

---

## 3. 操作系统与软件环境信息

### 3.1 操作系统

| 项目 | 值 |
| --- | --- |
| 系统 | Microsoft Windows 10 专业版（22H2） |
| 版本 / 构建号 | 10.0.19045 / Build 19045 |
| 架构 | x64 |
| 安装日期 | 2024-09-15 14:32:34 |
| 本次启动时间 | 2026-12-01 17:35:07 |
| 最近补丁 | KB5066791（2026-10-18） |
| PowerShell | 5.1.19041.6456 |
| 系统语言 / 区域 | zh-CN（中文-简体，中国） |
| 时区 | China Standard Time（UTC+08:00，北京/重庆/香港/乌鲁木齐） |

### 3.2 浏览器 / WebView2 / Node.js（诊断依赖）

| 组件 | 版本 / 路径 |
| --- | --- |
| Microsoft Edge（诊断用 headless） | 128.0.2739.79，`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe` |
| WebView2 Runtime（桌面工作台 UI 运行环境） | 128.0.2739.79（`C:\Program Files (x86)\Microsoft\EdgeWebView\Application\128.0.2739.79`） |
| Node.js（仅本次诊断脚本使用，非应用依赖） | v22.22.2，`C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2-6\node.exe` |
| 版本控制 | **未安装 git**；`D:\MiniMax H3` 不是 git 仓库，无提交历史，改动只能靠哈希/diff 追溯 |

### 3.3 应用内置 Python 运行时与依赖

| 组件 | 版本 |
| --- | --- |
| 解释器 | Python 3.12.7，`D:\MiniMax H3\runtime\python\python.exe` |
| FastAPI | 0.116.1 |
| Uvicorn | 0.35.0 |
| psutil | 7.2.2 |
| pydantic | 2.13.4 |
| websockets | 17.0.1（本记录中的 CDP 诊断脚本可直接用内置 Python 复现） |
| Pillow | 12.2.0 |
| torch / numpy / cv2 | 已安装（主运行时内可用；生成后端另有独立 Python overlay） |

### 3.4 ComfyUI / 生成后端

| 项目 | 值 |
| --- | --- |
| ComfyUI | 0.43.0，`D:\MiniMax H3\vendor\ComfyUI` |
| ComfyUI 端口 | 8188（修复时**未运行**，按需启动） |
| H3 依赖清单版本 | `20261107-cu130-complete-1`（`scripts/h3-dependencies.json`） |
| 运行时 Python overlay | `outputs/runtime/h3-python/20261107-cu130-complete-1`（另有 `20261025-turing-1`） |
| GPU 加速配置 | `sage_attention`（`config/h3-auto-acceleration.json`：`automatic: true`，`vram_gb: 16.0`，`base_steps: 12`） |
| 主要模型（vendor/ComfyUI/models） | `minimax_h3_fl2va_pruned_int8_convrot.safetensors` 19.53 GB；`minimax_h3_ref2va_pruned_int8_convrot.safetensors` 19.53 GB；`minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors` 21.33 GB；`qwen3vl_32b_minimax_h3_int8_convrot.safetensors` 25.28 GB；text_encoders/vae/loras/controlnet 等若干 |

---

## 4. 项目 / 应用安装信息

| 项目 | 值 |
| --- | --- |
| 安装根目录 | `D:\MiniMax H3`（目录创建时间 2026-11-30 22:11:40） |
| 最后安装/升级 | 2026-12-01 09:13（0.4.202 → 0.4.203 升级） |
| 桌面主程序 | `D:\MiniMax H3\MiniMax-H3-Workbench.exe`，20.6 MB，FileVersion **0.4.203**（`MiniMax H3 Workbench`） |
| 卸载器 | `D:\MiniMax H3\unins000.exe`（Inno Setup 51.1054.0.0） |
| UI 版本标记 | `web/studio/version.json` = `{"version": "0.4.203"}`；`config/service-upgrade-version.txt` = `0.4.203` |
| WebView2 缓存版本标记 | `config/workbench-web-cache-version.txt` = `workbench-0.4.203-cluster-only-20261201`（Rust 侧用它给 `http://tauri.localhost/?workbench-cache=...` 加版本参数，使 WebView2 丢弃旧前端缓存） |
| 桌面版 UI 来源 | 编译进 exe 的 Tauri 资源（origin：`http://tauri.localhost/`），**不在磁盘 `web/` 目录** |
| Web 工作台来源 | 磁盘 `D:\MiniMax H3\web\`，入口 `web/index.html`（`<base href="/assets/studio/">`），资源经清单版本前缀 `/assets/releases/<20位哈希>/` 提供 |
| 浏览器 UI 与桌面 UI 关系 | `/assets/studio/*.js` 由 `scripts/sync_browser_workbench.py` 从桌面源码 `desktop-workbench/src` 同步生成（本安装包**未随附** `desktop-workbench/src`，只含 `src-tauri/prompts`） |
| 桌面版升级历史（日志） | 0.4.155 → 0.4.200 → 0.4.202 → **0.4.203**（2026-12-01 09:13:16 还记录到一次 0.4.155 的 `desktop_started`，应为升级窗口期的旧版本实例，09:13:46 起为 0.4.203） |
| 官方更新通道（修复时点） | ModelScope `https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json` 返回 **0.4.203**（与已安装版本相同，无已发布修复版本）；GitHub releases 仅到 v0.4.9 |
| 运行中进程（快照） | 桌面 `MiniMax-H3-Workbench.exe` PID 32664；服务 `python.exe` PID 11088 |
| 服务启动命令（快照） | `"D:\MiniMax H3\runtime\python\python.exe" -u -X faulthandler -m app.server`，工作目录 `D:\MiniMax H3`，`MINIMAX_WEB_HOST=0.0.0.0`（由桌面版托管拉起） |
| 端点文件 | `outputs/runtime/service-endpoints.json` = `{"pid": 11088, "web_port": 7860, "comfy_port": 8188}` |
| WebView2 用户数据目录 | `C:\Users\Administrator\AppData\Local\local.minimax.h3.workbench\EBWebView`（含 `Default\Local Storage\leveldb`，本次故障状态即存于此） |
| 关键日志 | `logs/desktop-service-events.jsonl`、`logs/python-process-events.jsonl`、`logs/control-panel-service.log`、`logs/web-fault-<pid>.log` |
| 内置模型目录 | `models/` 仅 `clone`、`image-background` 两个目录；生成主模型在 `vendor/ComfyUI/models/` |

---

## 5. 故障现象

### 5.1 桌面版（用户主要使用入口）

窗口标题 `MiniMax H3 工作台 · v0.4.203`，页面能渲染出来，但：

- 概览页"服务状态"永久显示 **「正在检查 MiniMax H3 / 正在读取 Web 服务与 H3 节点状态」**；
- GPU 显存显示 `--`，最近任务永久 **「正在读取最近任务」**；
- 点击底部导航（概览 / 图片创作 / 视频创作 / 作品管理 / 设置）无反应；
- 点击「打开 ComfyUI 画布」「打开 Web 工作台」「打开日志」「启动服务」「刷新状态」等**所有按钮均无反应**（实测点击"打开 Web 工作台"不会出现新窗口/新进程）；
- 右下角托盘正常，只有 UI 死掉。

### 5.2 Web 工作台（浏览器打开 `http://127.0.0.1:7860/`）

若浏览器 localStorage 中也有同样的"进阶编辑"偏好，则页面直接显示错误占位：

```
工作台连接失败
Cannot access 'generationVideoPicker' before initialization。请确认 Web 服务已更新并重新启动。
[重新连接]
```

导航栏、页面主体全部不存在（DOM 被错误提示替换）。

### 5.3 日志侧证据

`logs/desktop-service-events.jsonl` 显示 17:33–17:48 期间多次启动桌面程序（`desktop_started`）**但完全没有 `service_started`**；`Get-Process` 无 python 进程、7860 无监听。说明前端 UI 崩溃导致"启动服务"路径根本没被执行（服务不是崩溃，而是从未被拉起）。

---

## 6. 复现方法

### 6.1 Web 工作台（最快，必现）

```powershell
# 1) 启动 Web 服务（独立测试端口，避免影响正式 7860）
cd 'D:\MiniMax H3'
$env:MINIMAX_WEB_HOST='127.0.0.1'
$env:MINIMAX_WEB_PORT='7862'
.\runtime\python\python.exe -u -m app.server
# 2) 浏览器打开 http://127.0.0.1:7862/ ，页面正常
# 3) 在控制台执行下面一句并刷新页面 → 必现“工作台连接失败”
localStorage.setItem('minimax.editor-mode.v1.video','advanced'); location.reload()
```

或直接运行随附脚本（headless Edge，自动打印状态并可点击导航验证）：

```powershell
$env:SEED_ADVANCED='1'
& 'C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2-6\node.exe' `
  'D:\MiniMax H3\docs\diagnostics-20261201\repro-web-workbench.mjs' 'http://127.0.0.1:7862/'
```

### 6.2 桌面版（复现用户现场）

1. 关闭工作台；
2. 设置环境变量 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--remote-debugging-port=9223'` 后启动 `MiniMax-H3-Workbench.exe`（仅调试用，日常启动不需要）；
3. `http://127.0.0.1:9223/json/list` 拿到页面 `webSocketDebuggerUrl`，用 `Runtime.enable` 监听 `Runtime.exceptionThrown`，即可看到第 7 节的异常栈；同时 `Runtime.evaluate` 可读取 `localStorage`；
4. 保证 `localStorage['minimax.editor-mode.v1.video']='advanced'`（或存在 `enabled:true` 的分段草稿）后重启应用 → UI 卡死复现。

### 6.3 稳定触发条件

- 曾经使用过**"进阶编辑"**（分段视频创作/克隆）并切换过模式 → `localStorage['minimax.editor-mode.v1.video']='advanced'`；
- 或存在 `localStorage['minimax.intervals.v1.video.<sourceKey>']` 且其中 `enabled:true`；
- 之后**下一次启动**工作台必然触发。清除浏览器数据 / 全新 profile 不触发（所以常规冒烟测不到）。

---

## 7. 根因分析

### 7.1 直接原因：模块顶层初始化顺序错误（TDZ）

`web/studio/demo-runtime.js`（修复前，安装时间戳 2026-12-01 07:56:24，291129 字节）：

| 位置（修复前行号） | 代码 | 说明 |
| --- | --- | --- |
| 4694 | `installVideoIntervals();` | 模块顶层初始化，构造 `IntervalEditor` |
| 1511–1516 | `function syncVideoGenerationButton(editor=videoIntervals) { ... if(editor?.enabled && !generationVideoPicker.selected()) ... }` | 顶层函数，被编辑器 `onUpdate` 回调调用 |
| 4707 | `const generationVideoPicker = bindGenerationPicker({...});` | 生成 API 选择器，声明在 4694 之后 |
| interval-editor.js:218 | `this.sync();`（构造函数结尾） | 构造期同步执行 `sync()` |
| interval-editor.js:333 → 566 | `this.render()` → `this.options.onUpdate?.(this);` | 渲染时同步回调 `onUpdate` |
| interval-editor.js:93–94 | `this.modePreference=localStorage.getItem('minimax.editor-mode.v1.<scope>'); this.enabled=this.modePreference==='advanced';` | 持久化偏好决定是否启用分段编辑 |
| interval-editor.js:303 | `this.enabled = this.modePreference ? this.modePreference==='advanced' : saved.enabled === true;` | 恢复草稿时也会把 enabled 置 true |

完整调用链（模块加载期同步执行）：

```
demo-runtime.js 顶层 (line 4694)
 └─ installVideoIntervals()
     └─ new IntervalEditor(...)                 interval-editor.js:218
         └─ this.sync()
             └─ this.render()                   interval-editor.js:566
                 └─ options.onUpdate(editor)    ← demo-runtime.js:1560
                     └─ syncVideoGenerationButton(editor)
                         └─ 访问 generationVideoPicker（const，line 4707，尚未初始化）
                             ⇒ ReferenceError: Cannot access 'generationVideoPicker' before initialization
```

`const/let` 声明的变量在模块顶层存在**暂时性死区（TDZ）**：在声明语句执行之前访问会抛 `ReferenceError`，这与"未定义变量"不同（`typeof` 也会抛），因此必须在初始化前提前声明或调整调用顺序。

### 7.2 为什么"所有按钮和导航都点不动"

异常在**模块顶层第 4694 行**抛出并向上冒泡到 module 顶层 → **模块剩余代码不再执行**，而绑定全部在异常之后：

| 未执行的关键初始化 | 影响 |
| --- | --- |
| `videoSourceEditor=bindVideoSourceEditor(...)`、`bindDesktopCommands()` | 视频创作页相关按钮无绑定 |
| `bindWorksPagination()`、`bindInterface()`（约 4704 行） | **底部导航栏、所有 `data-target` 页面切换、大量按钮的事件绑定** |
| `bindPerformanceSettings()`、`bindRemainingSettings()` | 设置页按钮无绑定 |
| `generationVideoPicker` / `generationApiSettings` 创建 | 生成 API 选择器初始化失败 |
| 模块末尾的轮询器、启动检查、服务启动入口 | **服务状态永远"正在检查"、Python 服务不会被拉起** |

即：HTML 静态框架能显示，但没有任何 JS 行为挂在上面 → 看起来就是"整页假死"。

### 7.3 为什么桌面版和 Web 版的症状略有不同

| 版本 | 入口 | 异常后果 |
| --- | --- | --- |
| 桌面版 | `index.html` 直接 `<script type="module" src="./demo-runtime.js">` | 异常为**未捕获的模块错误**，页面保留静态 DOM，表现为"UI 假死" |
| Web 版 | `desktop-bridge.js` 中 `await import('./studio/demo-runtime.js')` 包在 `try/catch` 里 | 异常被捕获 → `root.replaceChildren(错误提示)`，表现为"工作台连接失败"错误页 |

两者根因是同一份代码（桌面 UI 由 `desktop-workbench/src` 构建，Web 版由 `scripts/sync_browser_workbench.py` 从同一源码生成）。

### 7.4 为什么问题"突然出现"

0.4.203 引入/复用了"生成 API 选择器 + 分段编辑器"的初始化顺序问题。触发只需要一条**持久化偏好**（用户之前点过"进阶编辑"），所以：

- 全新安装、未使用进阶编辑的用户：正常；
- 使用过进阶编辑的用户：**下一次启动 100% 假死**，且重启、重装同版本都无法恢复（状态在 WebView2 localStorage 里）。
  这也解释了用户为什么反复重启桌面程序都无效。

---

## 8. 诊断证据

### 8.1 桌面版 WebView2 控制台异常（原始栈）

```text
Uncaught | ReferenceError: Cannot access 'generationVideoPicker' before initialization
    at syncVideoGenerationButton (http://tauri.localhost/demo-runtime.js?v=companion-20261128:1513:26)
    at Object.onUpdate (http://tauri.localhost/demo-runtime.js?v=companion-20261128:1560:7)
    at IntervalEditor.render (http://tauri.localhost/interval-editor.js:566:28)
    at IntervalEditor.sync (http://tauri.localhost/interval-editor.js:333:10)
    at new IntervalEditor (http://tauri.localhost/interval-editor.js:218:10)
    at installVideoIntervals (http://tauri.localhost/demo-runtime.js?v=companion-20261128:1518:18)
    at http://tauri.localhost/demo-runtime.js?v=companion-20261128:4694:1
```

> 桌面版内嵌的是 `?v=companion-20261128` 的构建，行号与 `web/studio/demo-runtime.js` 一致（两处同一源码）。

### 8.2 故障时桌面版 localStorage（WebView2，origin `http://tauri.localhost`）

关键键值（节选；完整键值可用随附脚本 `desktop-localstorage-dump.mjs` 导出）：

```json
{
  "minimax.editor-mode.v1.video": "advanced",          // ← 触发源：进阶编辑偏好
  "minimax.intervals.v1.video.new": "{\"version\":1,\"enabled\":true,...}",  // ← 分段草稿同样 enabled=true
  "minimax.intervals.v1.clone.empty": "{\"version\":1,\"enabled\":true,...}",
  "minimax-page": "overview",
  "minimax-theme": "night",
  "minimax.editor-mode.v1.clone": "simple"
}
```

### 8.3 Web 版修复前/修复后 DOM 快照

| 指标 | 修复前（预置 advanced） | 修复后（预置 advanced） |
| --- | --- | --- |
| `bootError` | `工作台连接失败 … Cannot access 'generationVideoPicker' before initialization …` | `null` |
| 底部导航按钮数 | `0` | `5` |
| 当前页面 | `null` | `overview` → 点击后 `works` / `settings` / `workbench` 均切换成功 |
| 未捕获异常 | TDZ ReferenceError | 无 |
| 分段编辑器 | 未初始化 | 已初始化，`advancedMode=true`（偏好保留） |

### 8.4 服务启动事件对比（`logs/desktop-service-events.jsonl`）

| 时间（UTC+8） | 事件 |
| --- | --- |
| 17:33:43 / 17:36:17 / 17:43:45 / 17:48:15 | 只有 `desktop_started`，**无 `service_started`**（UI 崩溃期） |
| 17:55:36 | `service_started`，pid 35752（状态复位后首次点击"启动服务"成功） |
| 17:57:27 | `service_started`，pid 11088（当前在跑的服务） |

### 8.5 修复前后截图

- 故障时（卡在"正在检查 MiniMax H3"，GPU/最近任务为空）：[before-stuck.png](./diagnostics-20261201/before-stuck.png)
- 修复后（服务运行中、GPU/最近任务/今日完成正常、导航可用）：[after-fixed.png](./diagnostics-20261201/after-fixed.png)

### 8.6 缓存前缀变化（证明客户端会取到新 JS）

`app/browser_assets.py` 的 `asset_prefix()` = sha256(`web/studio/manifest.json` + `web/desktop-bridge.js`) 前 20 位，Web 工作台资源 URL 为 `/assets/releases/<prefix>/`：

| 状态 | 前缀 |
| --- | --- |
| 修复前 | `9bd2fd74744ea2ae971e` |
| 修复后 | `2b71a0006f001f144c60` |

---

## 9. 修复内容

### 9.1 代码修复（永久生效于 Web 工作台）

文件：`D:\MiniMax H3\web\studio\demo-runtime.js`（291129 → 291387 字节，UTF-8/LF，无 BOM；语法检查通过）

```diff
--- web/studio/demo-runtime.js (pre-fix)
+++ web/studio/demo-runtime.js (fixed)
@@ -1426,6 +1426,9 @@
 let videoSourceEditor;
 let videoExampleRequest=0;
 let videoIntervals;
+// 分段编辑器在 installVideoIntervals() 里会同步触发 onUpdate，早于本文件的生成 API 选择器创建；
+// 先声明占位，避免在初始化完成前访问 const 绑定触发 TDZ 异常导致整个模块中断。
+let generationVideoPicker;
 let intervalSource = null;
 let intervalSourceDuration = 0;
 let intervalSourceUrl = '';
@@ -1510,7 +1513,7 @@
 }
 function syncVideoGenerationButton(editor=videoIntervals) {
   const button=qs('.generate');
-  if(editor?.enabled && !generationVideoPicker.selected())editor.syncButton(button);
+  if(editor?.enabled && !generationVideoPicker?.selected())editor.syncButton(button);
   else {button.disabled=false;button.removeAttribute('title');}
   button.disabled ||= runtime.submitting || imageVideoImporting;
 }
@@ -4704,7 +4707,7 @@
 bindInterface();
 bindPerformanceSettings();
 bindRemainingSettings();
-const generationVideoPicker = bindGenerationPicker({
+generationVideoPicker = bindGenerationPicker({
   kind:'video', picker:qs('.video-generation-api'), fields:qs('.video-generation-fields'),
   localFields:[qs('.video-local-fields')], enabled:() => !isNode() && !isCloud() && !window.MinimaxCloudPortal,
   onChange(profile) {
```

修复后的关键行号：

- `let generationVideoPicker;` → [demo-runtime.js:1431](../web/studio/demo-runtime.js#L1431)
- 可选链守卫 → [demo-runtime.js:1516](../web/studio/demo-runtime.js#L1516)
- 原位置赋值 → [demo-runtime.js:4710](../web/studio/demo-runtime.js#L4710)

**设计说明**

1. 采用本文件既有模式（`assetPicker` / `videoSourceEditor` / `videoIntervals`，以及克隆中心 `cloneMixedInput` 都是先 `let` 占位、后赋值），不改变任何业务时序；
2. 初始化前 `generationVideoPicker` 为 `undefined`，`!undefined` 为真，等价于"未选择外部生成 API"时调用 `editor.syncButton(button)`，与修复后正常路径行为一致；等 `generationApiSettings` 异步加载到 profiles 后 `onChange` 会再次刷新按钮状态；
3. `syncVideoGenerationButton` 其余调用点（提交、取消、导入等）均在初始化完成后，不受影响。

### 9.2 资源清单哈希同步（必须，否则客户端缓存旧 JS）

文件：`D:\MiniMax H3\web\studio\manifest.json`（30065 字节不变，仅 1 行哈希变化）

```diff
--- web/studio/manifest.json (pre-fix)
+++ web/studio/manifest.json (fixed)
@@ -169,7 +169,7 @@
   "studio/compute-node.js": "677910435f7a1d71def8470273e7dcbf555db8187f4c71f36086d572bd3f1bf4",
   "studio/compute-pool.css": "f8791993c293e18b7dbda4c6b277c61a6cce6dc8e984216d0027dd875dc225c8",
   "studio/compute-pool.js": "e651089973267f5a7e3706406ffdf1bae20bc4a7a967ef2b223108e51d9369c1",
-  "studio/demo-runtime.js": "c8ba4f7e2fa80eb7d433bbaba9b9a2fdaabfe96b9c3e642e7486e95ab1bae31b",
+  "studio/demo-runtime.js": "6faea3092bd38ef5f4dc655da7d9a076032cafd97ebe9e4c313d77a80fd12057",
   "studio/external-model-settings.css": "18fa56b3810c77041d561c7c896e3553a2dca26df285cf5627292f5c52368f48",
   "studio/external-model-settings.js": "6647550f25d29445e23d15e005598eac471aa16053db0ce43c677e5d1cc4387e",
   "studio/generation-api.css": "8a735b5e4e21cf9b5f4247d3485ad1880215b9ebb4f5ef14f1b25571a9c8720d",
```

`manifest.json` 由 `asset_prefix()` 参与计算版本前缀，所以 Web 工作台/局域网客户端会自动切换到新 URL，不会继续使用旧 JS 缓存。
已校验：`manifest.json` 的 **293 个条目哈希与磁盘文件全部一致**（除本处有意变更外无漂移）。

### 9.3 已安装桌面版（0.4.203 二进制）的状态复位 —— 过渡措施

**为什么必须单独处理**：桌面版 UI 是 Tauri 编译进 `MiniMax-H3-Workbench.exe` 的内嵌资源（已用标记文件实验证明：修改磁盘 `web/studio/demo-runtime.js` 并刷新 WebView2，抓取到的仍是 exe 内嵌旧版本，且旧构建为 `?v=companion-20261128`）。不重新构建 exe 无法替换前端，因此本次对"当前机器上已安装实例"做持久化状态复位：

1. 关闭工作台，设置 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9223` 启动一次（调试端口仅本机、仅该次启动有效）；
2. 连接 CDP，执行：

```js
localStorage.setItem('minimax.editor-mode.v1.video', 'simple');
location.reload();
```

3. 撤销调试启动，正常重启工作台（不带任何环境变量）。复位值与 WebView2 leveldb 均持久化成功（已通过"完全退出 → 重新启动"验证）。

**效果**：桌面版重启后立即恢复交互：导航栏可点击、服务状态正常刷新、点击"启动服务"成功拉起 Python 服务（`sage_attention` 模式下 `Web 已就绪，生成时启动模型 / 运行中`），GPU/最近任务/作品统计均正常加载。

**代价与限制**：桌面版"进阶编辑"的**持久化偏好**被重置为简洁模式（当次会话内仍可手动切回进阶编辑）。由于 0.4.203 的 exe 内仍是旧 JS，**如果用户再次切到"进阶编辑"并重启桌面版，旧 exe 会再次触发同样的 TDZ 崩溃**——需等包含本修复的下一次桌面构建安装，或再次执行上述状态复位。Web 工作台不受此限制（已永久修复）。

---

## 10. 验证记录

### 10.1 Web 工作台（修复后回归）

| 验证项 | 结果 |
| --- | --- |
| 预置 `advanced` 模式 + 硬刷新 | `bootError=null`，无未捕获异常，导航 5 个按钮全部可用，点击 works/settings/workbench 均正确切换，`advancedMode=true`（偏好保留） |
| 全新 profile（无状态） | 正常加载，无异常，导航点击正常（无回归） |
| 从桌面版实际服务 `http://127.0.0.1:7860/` 拉取资源 | 返回前缀 `2b71a0006f001f144c60`，内容包含 `let generationVideoPicker;` 与 `!generationVideoPicker?.selected()`，不含旧 `const generationVideoPicker =` |
| 语法检查 | `node --experimental-default-type=module --check web/studio/demo-runtime.js` → exit 0 |
| 清单一致性 | 293/293 条目哈希与磁盘一致 |

### 10.2 桌面版（状态复位后）

| 验证项 | 结果 |
| --- | --- |
| UI 启动 | 概览页正常：服务状态"运行中"、GPU 0.9/16 GB、内存 13.8/63.8 GB、今日完成 4、作品总数 4、最近任务 3 条 |
| 导航栏 | 通过真实鼠标事件（CDP `Input.dispatchMouseEvent`）点击作品管理/设置/视频创作/概览，页面全部正确切换 |
| 按钮 | 点击"启动服务"成功：`service_started` 事件（pid 35752 → 11088），状态变为"Web 已就绪，生成时启动模型 / 运行中" |
| 重启持久化 | 完全退出应用后重新启动，`minimax.editor-mode.v1.video` 仍为 `simple`，UI 不再假死 |
| 截图 | [before-stuck.png](./diagnostics-20261201/before-stuck.png) → [after-fixed.png](./diagnostics-20261201/after-fixed.png) |

### 10.3 未改动/未验证范围

- 未修改 `interval-editor.js`、`generation-api.js`、`desktop-bridge.js`、Python 后端任何代码；
- 生成任务（需要 ComfyUI/GPU 实际跑图）未触发，仅验证服务可用性与 UI 交互；
- 桌面版内嵌 JS 的修复效果无法在 0.4.203 上直接验证（等下一次构建）；
- 克隆中心页面（`web/clone-center`）的同类编辑器已确认使用 `let cloneMixedInput` 的 late-bound 模式，无此 TDZ 问题。

---

## 11. 回滚方法

修复前文件已按字节精确重建并校验（与修复前 `manifest` 中记录的哈希一致），保存于
`docs/diagnostics-20261201/original/`：

| 文件 | 字节数 | SHA-256 |
| --- | --- | --- |
| `original/demo-runtime.js` | 291129 | `c8ba4f7e2fa80eb7d433bbaba9b9a2fdaabfe96b9c3e642e7486e95ab1bae31b`（与修复前 manifest 条目完全一致） |
| `original/manifest.json` | 30065 | `85cd58319442fcd4ff7cdcbdc2c66ba951fa829d8cd466e4d20c810c90a97cf4` |

回滚命令（PowerShell）：

```powershell
$src = 'D:\MiniMax H3\docs\diagnostics-20261201\original'
Copy-Item "$src\demo-runtime.js" 'D:\MiniMax H3\web\studio\demo-runtime.js' -Force
Copy-Item "$src\manifest.json"    'D:\MiniMax H3\web\studio\manifest.json' -Force
# 让 Web 服务重新计算 asset_prefix（重启服务后浏览器会拿到旧版本 URL）
```

回滚后复原故障（预置 advanced 状态）即可再次复现，供后续排查。

---

## 12. 后续开发建议（重要）

### 12.1 永久修复必须落到桌面源码

真正的 UI 源码位于 `desktop-workbench/src/`（**本安装包未随附**，仅安装了运行时文件；`web/studio/` 是由 `scripts/sync_browser_workbench.py` 从该源码生成的副本）。请在下一次构建时把本次修改同步到 `desktop-workbench/src/demo-runtime.js`，否则新安装包内嵌的 exe 前端仍是旧逻辑。

**更彻底的结构性修法（推荐之一）**：

1. 把 `generationVideoPicker = bindGenerationPicker(...)`（以及 `generationApiSettings`）的初始化**移动到 `installVideoIntervals()` 之前**——与克隆中心 `web/clone-center/app.js` 中 `cloneMixedInput = new CloneMixedInput(...)`（在 `new IntervalEditor(...)` 之前）的顺序保持一致；
2. 或者让 `IntervalEditor` 构造期间不触发 `options.onUpdate`（例如首次回调推迟到 `requestAnimationFrame`/微任务，或构造期只做渲染、由调用方在初始化完成后显式触发一次 `onUpdate`），从结构上消除"模块顶层初始化顺序脆弱"这一类问题；
3. 统一规范：`demo-runtime.js` 所有可能被 `IntervalEditor` 构造期回调引用的顶层绑定，必须在该调用点之前完成初始化（建议改为 late-bound `let` + 初始化前守卫的既有模式）。

### 12.2 建议增加回归测试（防止再次回归）

- **Web 工作台自动化**：headless Edge/Playwright 打开页面，预置
  `localStorage['minimax.editor-mode.v1.video']='advanced'`（以及 `minimax.intervals.v1.video.new` enabled:true），
  断言：无 `ReferenceError`、`.dock button[data-target]` 数量为 5、点击后 `.page.active` 正确切换；
- **桌面版自检**：如上方法用 `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=...` 做启动冒烟（CI/发布前手动执行）；
- **静态检查**：对 `demo-runtime.js` 这类模块顶层初始化的脚本，检查"初始化函数调用点之前是否引用了其后 `const/let` 声明"（可用 ESLint `no-use-before-define` 变体或自建脚本扫描）。

### 12.3 发布/升级注意事项

- **桌面版**：升级安装包必须重新构建并把本修复编入内嵌资源；同时确认安装包更新
  `config/workbench-web-cache-version.txt`（例如 `workbench-0.4.204-xxx` 新 tag），否则 WebView2 可能继续从缓存读取旧 `tauri.localhost` JS，导致"装了新版仍复现"；
- **Web 工作台**：修改 `web/studio/*.js` 后**必须同步更新 `web/studio/manifest.json` 中对应哈希**（`app/browser_assets.py` 的前缀缓存依赖它），否则浏览器/局域网客户端可能长期使用旧文件；
- 安装包未提供前端源码，后续排查桌面版前端问题请使用本记录的 WebView2 远程调试方法（`WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`），无需改动安装包；
- 记录时点官方更新通道（ModelScope `updates/latest.json`）最新版本 = **0.4.203**，与故障版本相同，即当时不存在官方已修复版本；GitHub releases 仅到 v0.4.9。

### 12.4 产品健壮性建议（可选）

- 当前前端启动异常会导致"服务永远不启动 + UI 全死"且无任何用户可见错误。建议 Rust 侧或启动引导层增加兜底：前端模块加载失败时仍能提供"重启服务/打开日志/重载界面"的最小操作区，并显示可诊断的错误文本；
- 桌面版可考虑在 WebView2 启动参数/初始化脚本中监听 `window.onerror`/`unhandledrejection` 并写入 `logs/`，便于后续现场诊断（当前 `logs/web-fault-*.log` 只记录 Python 侧 fault）。

---

## 13. 附录

### 13.1 本次修改文件清单与哈希

| 文件 | 修改前 | 修改后 |
| --- | --- | --- |
| `web/studio/demo-runtime.js` | 291129 B，sha256 `c8ba4f7e…bae31b` | 291387 B，sha256 `6faea3092bd38ef5f4dc655da7d9a076032cafd97ebe9e4c313d77a80fd12057` |
| `web/studio/manifest.json` | 30065 B，sha256 `85cd5831…97cf4` | 30065 B，sha256 `64DE1050819E9FB1ECFA5A7E5ACCD49EB6676449DA6B4E7AA4CAEC5C960229B7` |

未改动：`web/index.html`、`web/studio/interval-editor.js`、`web/studio/generation-api.js`、`web/desktop-bridge.js`、`app/**`（Python 后端）。运行期还有 `outputs/runtime/service-endpoints.json`、`logs/*` 由应用自身更新，属正常运行时数据。
另外新增 `docs/` 目录用于存放本记录及诊断产物（纯文档，不参与应用运行、不参与升级/校验）。
注意：`docs/` 位于安装目录内，应用重装/升级时可能被清理，重要记录请另行备份。

### 13.2 随附诊断产物（`docs/diagnostics-20261201/`）

| 文件 | 用途 |
| --- | --- |
| `before-stuck.png` | 故障现场截图（桌面版卡在"正在检查 MiniMax H3"，GPU/最近任务为空） |
| `after-fixed.png` | 修复后截图（服务运行中、数据正常、导航可用） |
| `demo-runtime.diff` | 本次代码修改的 unified diff（可直接 `git apply` 到对应源码） |
| `manifest.diff` | 资源清单哈希修改 diff |
| `original/demo-runtime.js` | 修复前文件字节级备份（哈希已校验，见第 11 节） |
| `original/manifest.json` | 修复前清单字节级备份 |
| `repro-web-workbench.mjs` | Web 工作台复现/验证脚本：headless Edge(CDP 9334) 打开页面，`SEED_ADVANCED=1` 预置 advanced 状态，输出 boot 状态/异常/导航点击结果 |
| `desktop-webview2-diagnostics.mjs` | 桌面版 WebView2 诊断：连接 `127.0.0.1:9223`，重载页面并采集 DOM/console/network/异常/导航点击 |
| `desktop-localstorage-dump.mjs` | 桌面版 WebView2 localStorage 全量键值导出（用于确认 `minimax.editor-mode.v1.video` 等状态） |
| `desktop-state-repair.mjs` | 桌面版状态复位脚本：把 `minimax.editor-mode.v1.video` 置为 `simple` 并重载，然后验证导航与服务启动 |
| `desktop-asset-source-check.mjs` | 验证桌面版前端资源来自 exe 内嵌（改磁盘文件后抓取内容不变），用于解释"为何要重建桌面版" |

> 注意：`.mjs` 脚本中的 Edge/Node 绝对路径为本机路径（`C:\Program Files (x86)\Microsoft\Edge\...`、`C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2-6\node.exe`），换机器需按实际路径调整；也可用内置 Python 3.12（含 `websockets` 17.0.1）改写。

### 13.3 常用诊断命令

```powershell
# 查看当前服务端点 / 进程
Get-Content 'D:\MiniMax H3\outputs\runtime\service-endpoints.json'
Get-CimInstance Win32_Process -Filter "Name='python.exe'" |
  Select-Object ProcessId, ParentProcessId, CommandLine, CreationDate | Format-List

# 手动启动 Web 服务（不影响桌面版的方式：独立端口）
cd 'D:\MiniMax H3'
$env:MINIMAX_WEB_HOST='127.0.0.1'; $env:MINIMAX_WEB_PORT='7862'
.\runtime\python\python.exe -u -m app.server

# 带 WebView2 调试端口启动桌面版（仅诊断用）
$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS='--remote-debugging-port=9223'
Start-Process 'D:\MiniMax H3\MiniMax-H3-Workbench.exe' -WorkingDirectory 'D:\MiniMax H3'
# 随后访问 http://127.0.0.1:9223/json/list 获取页面 ws 地址

# 读取桌面版 WebView2 localStorage（先用上面方式带调试端口启动应用）
& 'C:\Users\Administrator\.workbuddy\binaries\node\versions\22.22.2-6\node.exe' `
  'D:\MiniMax H3\docs\diagnostics-20261201\desktop-localstorage-dump.mjs'

# 检查清单哈希一致性（Web 资源）
& 'D:\MiniMax H3\runtime\python\python.exe' -c @"
import hashlib, json, pathlib
root = pathlib.Path(r'D:\MiniMax H3\web')
man = json.loads((root/'studio/manifest.json').read_text(encoding='utf-8'))
bad = [rel for rel, exp in man.items() if not (root/rel).is_file() or hashlib.sha256((root/rel).read_bytes()).hexdigest() != exp]
print('bad:', bad)
"@
```

### 13.4 关键时间线（2026-12-01，UTC+8）

| 时间 | 事件 |
| --- | --- |
| 17:33:18 | 用户通过托盘退出旧服务（pid 220268） |
| 17:33:43 / 17:36:17 / 17:41:07 / 17:43:45 | 用户多次重启桌面版；均只有 `desktop_started`，无 `service_started`（假死期） |
| 17:41 ～ 17:48 | 本次诊断：确认桌面版 UI 假死、拿到 WebView2 异常栈、定位 TDZ 根因、确认桌面前端为 exe 内嵌 |
| 17:53:52 | 修改 `web/studio/demo-runtime.js` |
| 17:54:30 | 更新 `web/studio/manifest.json` 哈希 |
| 17:54 ～ 17:55 | 通过 WebView2 CDP 复位桌面版持久化偏好（`advanced` → `simple`），重启后导航恢复可点击 |
| 17:55:36 | 状态复位后点击"启动服务"成功（服务 pid 35752） |
| 17:57:27 | 服务重启为 pid 11088（当前运行） |
| 17:57:46 | 桌面版以正常方式重启（PID 32664），UI/导航/服务验证通过 |
| 18:09 ～ 18:12 | 采集硬件/系统环境快照，生成本记录 |

### 13.5 术语

| 术语 | 说明 |
| --- | --- |
| TDZ | Temporal Dead Zone，`let/const` 声明执行前的不可访问区间，访问即抛 `ReferenceError` |
| WebView2 | Microsoft Edge 内核的嵌入式浏览器控件，Tauri v2 在 Windows 上使用它渲染桌面版 UI |
| `asset_prefix` | `app/browser_assets.py` 用 `web/studio/manifest.json` + `web/desktop-bridge.js` 内容哈希生成的前 20 位资源版本前缀 |
| `tauri.localhost` | Tauri 桌面版内嵌前端资源的虚拟 origin（非真实 HTTP 服务） |
| late-bound | 先用 `let` 声明占位、在初始化阶段末尾再赋值，供提前调用的回调安全引用 |

---

*记录生成：2026-12-01 18:15（UTC+8）；本次修改仅涉及 `web/studio/demo-runtime.js` 与 `web/studio/manifest.json` 两个文件，均已在第 13.1 节给出哈希。*
