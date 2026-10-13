# [CODEX_LONG_TASK_CONTINUE_V3] ComfyUI 异常动态库加载修复

- 当前状态：修复、异常文件隔离、ComfyUI 重启和真实节点验证完成；按用户授权关闭 8188 外网穿透。
- 下一步：正常使用工作台；不要重新启用未经保护的 8188 穿透。
- TODO：无本次修复待办。
- 最近验证：27 项单测通过；真实 API 执行 4 项通过；H3 节点全部可用；两条 Frpc 连接均 reload success，运行状态中无 cfy 映射。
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
