# 最新 Linux 云服务器部署交付

[CODEX_LONG_TASK_CONTINUE_V3]

- 当前状态：完成。已按最新有实机安装记录的 AutoDL/Linux 0.1.34 整理可转发交付包，应用 ZIP 保持原字节。
- 下一步：接收方按包内 `README.md` 选择已有完整节点升级或新 AutoDL 实例安装，并在目标实例完成图片/视频验收。
- TODO：无本地交付待办。未在新租用的 GPU 云主机上启动服务或生成；不代替其他用户实施上线。
- 最近验证：原包 750 项应用文件、303 项 Web 哈希一致；两份 Linux 依赖匿名完整回下载 SHA-256 均匹配；外层 ZIP 校验后在 WSL Ubuntu/Python 3.12 实解包，首次初始化、依赖补齐/重入、本地升级 0.1.33 → 0.1.34 和同版不覆盖通过，升级过程的 Supervisor 和健康检查调用使用桩；原分支 Linux 测试 43 项通过。
- 分支与提交：交付在 `fix/service-log-retention` 本地提交；应用来自 `deploy/autodl17-20261202` 实机部署构建 `25475e08761a124d895da9c6a045735527cc4ad4`。未公开发布、未改魔塔清单、未推送 GitHub。
- 阻塞：2026-12-03 原 AutoDL 实例根地址和版本接口返回 HTTP 404，不能复核当前实例运行状态；结论以 2026-12-02 安装记录为准。

## 交付与版本依据

- 外层文件：`release/cloud-server-linux-0.1.34-handoff/MiniMax-Cloud-Server-Linux-0.1.34-Deployment.zip`，25,696,657 字节，SHA-256 `2ccd29a87f59d6b23cc8077d47e150eb8fe5d2cd4d06648f4ad72266549c0e42`；旁附 `.sha256`。
- 内层原包：`release/autodl17-0.1.34/minimax-server-linux-0.1.34.zip`，25,647,147 字节，SHA-256 `93a8216d42d82de024f808d49be854ab33cae6b59b2d9ff1ec724fe1e01cba97`。Web 0.4.203；Linux 兼容依赖 `20261103-openjutsu-linux-1`，Python 3.12 / ComfyUI 0.43.0。
- 版本安装和实机验证来源：`deploy/autodl17-20261202` 的 `开发任务/384-十七号AutoDL服务器累计升级.md`；本次转交未纳入只在桌面线验收的源码。魔塔 Linux `latest.json` 普通和防缓存查询均返回 0.1.3，0.1.34 的构建清单 URL 返回 404，不能当作公开下载地址。两份依赖 ZIP 可匿名完整下载，大小分别 141,876,321 和 97,716,723 字节。
- 交付包只含原应用、构建凭据、匿名依赖验证、首次部署模板和部署说明；没有私有配置、任务/作品、权重、运行时、依赖 ZIP。已有节点使用现有更新器；不允许用完整包替换公开视频/克隆精简版。
