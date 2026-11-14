# 289-MiniMax图片模型接入

[CODEX_LONG_TASK_CONTINUE_V3]

当前状态：本机部署、真实生成及页面验收完成；本任务修改已独立暂存并验证，提交标识见本分支最新feat(images)记录。
下一步：日常使用图片创作页选择 MiniMax Image；本任务未要求安装器发布。
TODO：无本机接入阻塞。原生4K、多参考图上限及透明背景未在本轮穷尽实测。
最近验证：79项后端回归通过；Edge真实页面提交成功、脚本错误0；主服务2K文生图13.7秒，单图编辑33.4秒。
Git：分支 feat/minimax-image-studio，起点 aaeb34d7；只暂存本任务新增文件及共享文件内本任务修改，既有未提交功能保留。未push。

## 交付与验收

- 页面保留Qwen Image、Krea2，新增MiniMax Image；批量、种子、画幅、参考图片、图库、下载复用现有服务。模型切换固定6步CFG1，拒绝不兼容采样参数/蒙版；4K标注原生。低于4MP时在至少4MP画布采样再缩小导出。
- 新模型 `minimax_h3_image_pruned_w4a8.safetensors`，12549794530字节，SHA256 `517cc19b85348386f4df7c806dce80d839d0899e7cdaa3e1dbb09de964381dbb`。
- 图片VAE `minimax_h3_image_vae_fp16.safetensors`，1168505312字节，SHA256 `d80e9c2e5cfc9844869961ff5a58c9a9e52182df6bfb30b26018dd7f348721af`。
- 两项均由Comfy-Org魔搭仓库下载并完整校验；仅新增约13.72GB，不下载BF16/INT8生图重复版本或扩写模型。复用既有27141342152字节H3 INT8编码器。
- ComfyUI原版0.43定向回补0.45.2图片支持，GPL来源及逐文件哈希在 `comfy_extensions/minimax_image_compat`；原文件备份 `backup/v059-minimax-image-core`。兼容层在原依赖校验与启动链路衔接，避免被旧包覆盖；保留VSA gate完整性检查。
- 2K文生图任务 `fd95ec91f3f1462b8cca3d209bce7052`，图片服务44.6秒，后端43.15秒，输出红茶壶，已视觉检查。
- Edge当前页面真实上传单图、提交编辑任务 `de14cfb0dc92418f90b92f437dcd523e`，2K、33.4秒，后端31.70秒，红茶壶成功改蓝；截图及原图已检查，浏览器脚本错误0。
- 正常主服务7860页面再提交2K文生图 `a227476c322d47fd97061682aecf5f50`，13.7秒，后端12.33秒，图片 `d2d0330659374228a2526591abc4892a.png` 进入正常作品库；页面脚本错误0。
- 证据 `outputs/minimax-image289/`，含任务JSON、浏览器截图、校验和运行日志。输入输出均保留。Qwen/K2既有服务与API回归通过；本轮没有额外生成Qwen/K2新图片或H3视频。
- 2026-11-14已检查GitHub远程；当前分支无明确上游，未自动推送累计817个独立提交，已记录当日检查日期。

## 使用

打开正常工作台图片创作页，模型选择 MiniMax Image，建议从2K开始。现有可选模型不删除。主服务保持运行，后端由现有启动链路托管。
