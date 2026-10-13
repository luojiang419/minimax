# ComfyUI 输入节点可触发动态库加载

- 表现：Windows 弹出 python.exe“损坏的映像”，路径指向 ComfyUI input 中的 `libcuda_kx*.so`，错误 0xc000012f；日志显示 StringFormat 调用 ctypes，随后 WinError 193。
- 根因：异常请求通过 Python 格式化字段属性链进入节点对象的模块全局，再调用动态库加载器。文件为 Linux ELF，且包含下载执行外部脚本的内容。KJNodes 的内存快照直接 pickle.load 也能加载全局函数，不能视为普通图片或模型输入。
- 修复：`comfy_extensions/input_safety.py` 只允许格式化直接命名字段，快照使用拒绝全局对象的 Unpickler；`app/comfy_safety.py` 在后端启动前安装两个定向补丁。先静态检查异常文件，再隔离并保留哈希和日志，禁止通过 pickle.load 做检查。关闭用户未主动授权的 8188 穿透，热重载后用 Frpc 本地管理 API 回读运行状态。
- 验证：2026-10-13 的 27 项单测与 4 个真实节点图通过，普通格式化／快照正常，属性链和快照函数调用被阻断；H3 节点检查通过。此次 ELF 加载失败不等于已经完整排除其他入侵路径。
