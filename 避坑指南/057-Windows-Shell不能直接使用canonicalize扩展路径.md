# Windows Shell 路径与文件系统路径不同

表现：文件存在，但 SHParseDisplayName 返回 0x80070057。

根因：Rust canonicalize 返回带 \\?\ 前缀的路径；Shell 名称解析不能直接使用该格式。

解决：保留 canonicalize 的文件存在检查，将盘符路径与 UNC 前缀转换为 Shell 格式后调用。项目现有 display_install_path 可复用。

验证：直接运行生产 Rust 函数，修复前失败、修复后成功，并读取 Shell.Application 的目录及 SelectedItems。另写测试程序若省略 canonicalize，会错误地得到通过结论。
