# 当前服务器 H3 配置归档（2026-10-28）

来源：`autodl-pro-7931da01c9f9`，通过 SSH 和本机 HTTP GET 只读采集。面向新服务器复现配置；不包含系统镜像、模型本体、Python/ComfyUI 运行环境、API 密钥或用户媒体。

主说明：[云服务器部署方法](../../../../云服务器部署方法.md)。当前 H3 为 SageAttention / 默认8步 / Ref2VA / lowvram / 显存预留0GB / native分配器。RTX4090 48GB，Linux0.1.9，独立ComfyUI0.39.0。

| 文件/目录 | 内容 |
| --- | --- |
| `h3-effective-config.json` | API 返回、实际生效值、82项分辨率、进程参数/环境、助手接口脱敏摘要 |
| `config/` | 当前H3、克隆、机位引导、助手总开关及服务/更新设置；无供应商密钥 |
| `runtime-summary.json` | 系统、GPU、包版本、端口、服务状态、辅助运行时目标；历史repair状态带原时间 |
| `active-models.json` | 全部17项活动资源：14公共权重+3小文件，大小/SHA/真实源/用途清单键/URL/校验依据 |
| `base-public-links.json` | 底座ComfyUI全部1727项公共文件引用；包含其他工作流，未重新哈希 |
| `models-with-observed-candidates.json` | 完整原清单加本机真实公共候选路径，用于核对后在新机建立链接 |
| `deployment/` | 服务器实际启动、网关、Supervisor、GPU修复、模型准备、缓存与更新文件；node-env.example.json可作为新机基线 |
| `gateway-runtime/` | 当前网关package及lock，未携带node_modules |
| `scripts/` | 服务器当前完整依赖和H3/图片/克隆/超分/镜头模型清单；存在清单不代表所有可选资源已安装 |
| `app/` | 当前服务器H3配置/工作流/显存/VSA实现快照，用于解释参数；不是完整应用 |
| `workflows/` | 当前服务器动态构造的7份示例图，未提交；占位prompt/seed/参考图 |
| `registered-nodes-verification.json` | 真实ComfyUI接口核对18类所需节点全部注册，以及模型选择列表 |
| `source-files.sha256.json` | 回下载原文件的SHA256；node-env仅保留原指纹及单独非敏感example |
| `application-files.sha256.json` | 300项当前服务器应用/主机代码指纹；不是源码备份 |
| `archive-files.sha256.json` | 归档交付文件自身校验值（不含该清单自身） |

配置记录与实际部署请区分：不能把这个资料目录解压成完整运行环境。镜像中的模型软链接仍依赖新实例的公共模型挂载；助手权限须在新服务器私下重新配置。`camera-guide.json`已关闭，旧素材引用仅供记录，素材未随归档迁移。按主说明顺序复用当前完整镜像/应用及配置后再验收。
