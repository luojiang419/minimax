# H3 提示词规则

`base-cn.txt`、`ref-cn.txt` 来自本机 `C:/Users/jiang/.codex/skills/h3-prompt-writing/references/`，于 2026-09-15 随桌面程序内置。规则通过 Rust `include_str!` 打包，不依赖用户安装目录。

- 首尾帧/纯文本使用 base；多参考模式使用 ref。
- 优化接口接收用户提示词、时长和素材文件名/角色清单；当前不发送原始图片和视频，不声称已经识别画面。
- Responses 与 Chat Completions 返回文本均支持；多个已启用配置按保存顺序失败切换。Azure 专用部署/API version 协议暂不支持。
- API Key 使用 Windows DPAPI 加密后保存在本机配置中，密文绑定 Windows 账户；迁移到其他账户需要重新填写。
