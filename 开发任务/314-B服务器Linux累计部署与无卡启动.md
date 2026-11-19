[CODEX_LONG_TASK_CONTINUE_V3]

# B 服务器 Linux 累计部署与无卡启动

- 当前状态：B 已部署 Linux 0.1.19，Web 工作台 0.4.182。公网 HTTPS、API 和集群页面通过无卡验收。
- 下一步：B 租到 GPU 后检查 CUDA、ComfyUI、模型挂载和节点注册，再验证 H3 视频、Qwen 2.1 图片及 Openjutsu。
- TODO：真实生成；MiniMax Image、本机扩展工作流和 MOSS 等平台专用运行环境的 Linux 适配。
- 最近验证：179 项本地回归通过；B 的 601 个应用文件、224 个 Web 清单条目和 4,013 个核心依赖文件逐个通过 SHA-256 校验。公网 1440 px 和 390 px 的概览、视频创作、图片创作、作品管理和集群服务器页面均无 JS 异常、静态资源错误或横向溢出。
- Git：deploy/b-linux-no-gpu-20261119，已部署源码 134d6b59，开发基线 cb701258。当前分支无对应远程跟踪分支，未推送。
- 阻塞：B 当前无可用 GPU。A 的集群健康接口仍返回升级前已见的 404，本次仅维护 B。

## 部署与恢复

- 从本地主开发分支构建，选用 823c9443 已验收的 0.4.182 网页版本与图片准备界面。保留 3de3ab44 所属 Linux 快照和 GPU 覆盖层，哈希与 B 原有实际快照一致。完整启动参数、模型清单与节点文件继续按版本化依赖校验。
- 通过标准 Linux 构建生成 ZIP，23,514,622 字节，SHA-256 为 512e69eb6a82df4fe68fd2c6a32a642f7497f6b135d75c82a73a2bba5c47b014。使用包内更新引擎在 B 完成任务空闲检查、受管文件备份、安装及 API 恢复。此版本为 B 定向部署，魔塔更新通道不变。
- API 和网关在线。Supervisor 记录 ComfyUI 以状态 0 正常退出，GPU 看门狗复查无卡后保持该状态。停止了升级前遗留的 GPU 修复进程与模型扫描。当前启动器无卡时跳过 CUDA 和模型修复，持有 GPU 时继续使用原 CUDA 检测、自动补齐和模型修复流程。
- B 已安装并执行验证 /etc/autodl.sh，入口仍由原 Supervisor 管理。该验证未要求平台重启实例。保留 B 的节点 ID、调度资格、原助手和服务配置、模型以及输入输出。应用启动时重写集群目录并初始化默认加速配置，上线前后的任务接口均为空。
- B 上的 0.1.18 应用备份由更新事务保存在 /root/minimax-node/outputs/runtime/server-updates/backups/0.1.18-a426913d768d47c390cd7c552221a9fe。原 Supervisor 配置保存在 /root/minimax-node/outputs/runtime/b-linux-314/supervisord.ini.before。
- 验收凭据位于主工作区 outputs/b-linux-314 下的 server-verification.json、browser-verification.json 和 bundle/linux-build-receipt.json。公网入口为 https://uu825539-7941810f82ab.westd.seetacloud.com:8443/。

## 后续工作流验证

- 本轮仅验收无卡部署和核心 Linux 依赖。MiniMax Image 自动补齐仍绑定 Windows 工作台后端布局，扩展工作流与 MOSS 现有自动补齐清单仍为 win_amd64。它们需要单独准备 Linux 兼容环境，再做 GPU 功能验收。
