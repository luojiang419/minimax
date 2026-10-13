# [CODEX_LONG_TASK_CONTINUE_V3] ComfyUI 异常动态库加载修复

- 当前状态：全部完成；工作台 0.4.113 已发布魔塔自动更新通道，公开安装包和清单均核验通过。
- 下一步：工作台检查更新并安装；其他电脑安装后重启本地服务以加载防护。本机上一阶段已重启且防护生效。
- TODO：无本次修复或发布待办。
- 最近验证：27 项修复单测和 4 个真实节点图通过；25 项发布静态/资源检查通过；Release/Inno 构建成功；安装包匿名完整回下载及 Range 校验通过；普通和防缓存清单均为 0.4.113 且全部字段一致。
- branch/commit：`fix/comfy-unsafe-inputs` / 本任务提交见 Git HEAD；当天同步记录已存在，本次不推送。
- 阻塞：无；未开展完整系统入侵调查，无法据此断言不存在其他影响。

## 根因与验收

截图中的 `libcuda_kx903036.so` 为 ELF 文件，不是 Windows CUDA 驱动。请求通过 StringFormat 的属性遍历进入 ctypes 动态库加载器，触发 WinError 193；该文件还包含下载并执行外部 shell 脚本的内容。输入中的部分 pickle 包含全局函数调用，不能直接反序列化。

限制格式化字段为直接命名参数，保留常规格式规格、转换与嵌套规格；CUDA 内存快照仅允许基础数据反序列化。补丁由应用启动时安装到忽略的 vendor 目录，保留上游文件结构，不升级模型或重新安装 CUDA。验收覆盖正常文本格式化、恶意属性链阻断、正常快照和函数调用拒绝，以及重启后的真实 API 节点执行。

## 实施与验证

- 新增 `comfy_extensions/input_safety.py`、`app/comfy_safety.py` 和定向测试；现有 `_install_h3_diagnostics` 启动安装步骤同时更新输入限制，避免 vendor 重建后丢失本次修复。仅修改 StringFormat 格式化调用和 KJNodes 内存快照加载调用，不改模型实现。
- 静态检查 pickle 操作码，没有反序列化异常文件；共隔离 56 个文件到 `.tmp/comfy-input-incident-20261013/quarantine/`，manifest 保存文件名、原因和 SHA-256。出错请求历史、旧日志及两个被修补节点源码同目录保留；不进入 Git。
- 用户明确回答“没有，可以关闭该端口的穿透”。从 Frpc-Desktop 两份正在使用的服务器 TOML 中移除 localPort=8188 的 cfy 代理，其余 11 条代理各自保持原值。原始含凭据配置只保存在忽略的事件目录，未输出或提交。两次热重载成功；通过各自本地管理 API 回读，两条连接中 cfy 代理均不存在，当前剩余代理计数为 11/11。
- 确认队列为空后，仅结束本仓库的 ComfyUI 进程，通过现有 ComfyClient 启动路径恢复；H3/Sage Attention/调度器等节点检查 ok，无 missing。未结束应用服务或其他 Python 程序。
- `python -m unittest tests.test_comfy_input_safety tests.test_comfy_single_instance tests.test_h3_stall_recovery -v`：27 项通过。
- `.tmp/validate_comfy_input_safety.py` 真实提交 4 个无需生成视频的节点图：普通文本格式化成功；属性遍历被 ValueError 拦截；基础 CUDA 内存快照生成 HTML 成功；包含无害 print 调用的测试 pickle 在调用前被 UnpicklingError 拦截。结果保存在事件目录 `validation/`。未运行完整视频生成。
- `.so` 的此次 Windows 加载失败已由 WinError 193 及 ELF 文件头证实；异常内容明确包含外部脚本下载执行指令，但没有据此宣称系统已被成功入侵或完整排除风险。8188 曾被外网映射，具体请求来源未从日志确定。

## 0.4.113 魔塔发布（2026-10-13）

用户明确追加授权“现在发布到魔塔”。沿用 `jiangjiang419/minimaxh3`，发布前公开清单为 0.4.112，新版本化包地址返回 404。保持同一任务文档；版本与缓存同步更新至 0.4.113，新增升级包的 `comfy_extensions/` 分发声明，排除 Python 缓存，确保 `input_safety.py` 和现有诊断扩展随更新交付。未打包本机异常文件、隔离证据、配置凭据或模型。

- 25 项桌面静态/资源测试通过；7 处版本文件核对通过，克隆中心 Web 与桌面内嵌资源字节一致；升级包扩展声明及源文件核对通过。Release 编译和 Inno 构建成功，未执行安装器或重新安装本机。
- 主程序：`.tmp/workbench-release-target/release/minimax-h3-workbench.exe`，7,432,704 字节，FileVersion/ProductVersion 均为 0.4.113。
- 安装包：`release/workbench-upgrade-0.4.113/MiniMax-H3-Workbench-Setup-0.4.113.exe`，4,732,298 字节，ProductVersion 去除 Inno 资源填充空格后为 0.4.113。
- 本地及匿名完整回下载的 SHA-256：`ff2e07efb60701ee8a420f7e4c4d3831372fcbd300449563a2ca3fa3714ee1be`；完整下载 HTTP 200；1024 字节 Range 请求 HTTP 206。
- 顺序：版本化包上传成功 → 匿名完整下载及哈希验证成功 → 上传 `updates/latest.json` → 普通地址与防缓存地址回读均 HTTP 200、版本 0.4.113，中文说明及所有资产字段与本地清单一致。
- 安装包：[魔塔 0.4.113](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/releases/0.4.113/MiniMax-H3-Workbench-Setup-0.4.113.exe)。
- 自动更新清单：[latest.json](https://modelscope.cn/models/jiangjiang419/minimaxh3/resolve/master/updates/latest.json)。
- 公开说明包含本次输入限制，以及此前已在当前代码中验证通过的服务归属和克隆对比导出修复；明确提醒更新后重启本地服务。升级包不会改动其他电脑的 Frpc 配置或自动清理其输入文件。
- 旧公开清单、回下载安装包和验证记录位于忽略目录 `.tmp/modelscope-verify-0.4.113/`；没有解包运行安装器，未做完整视频生成。按既有规则仅本地 Git 提交，不推送 GitHub。
