[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen2.1图片提示词AI优化

状态：实现、本地回归和Linux 0.1.1魔塔发布完成；生产部署被原实例失联阻塞。
下一步：服务器恢复或获得新实例地址后，经左上角检查更新入口等待任务空闲安装，再验证真实文生图/编辑及界面。
TODO：恢复服务器连接、空闲更新、真实文生图/编辑及界面验收。
最近验证：相关回归合计99项通过；新模块Ruff、跨版本发布约束及共享Web同步检查通过。真实节点助手deepseek-flash完成文生图/带图编辑规范改写，分别2.37/2.81秒，无GPU调用。
Branch/Commit：feat/node-monitor-and-clone-parity；实现9c2c4dc；当日Git同步已检查，后续仅本地提交。
阻塞：2026-10-18 20:49左右原Web根地址和API均返回AutoDL平台404，SSH端口拒绝连接；已向用户询问实例是否重启/更换。此前页面显示用户视频任务运行，禁止强制重启。只在当前聊天实施，不向其他聊天发送消息。

## 已完成实现与证据

- 固定上游QwenLM/Qwen-Image-2.1的ab96caa944157ca28a4f36b695c3047549f48f98，逐字保存官方t2i/edit模板及许可证，来源见third_party/qwen-image21/prompt_rewrite/UPSTREAM.md；复用配置助手，不声称部署官方微调PE权重。
- app/image_prompt_optimizer.py调用既有Chat Completions/Responses适配，校验官方JSON、画幅、图片引用和指定画面文字；透明背景使用官方RGBA前后缀。带图接口明确不支持时才降级文字优化并标明；其余失败停止生成，不静默回退原文。
- app/image_studio.py在依赖准备和GPU锁之前优化；保留raw_prompt、optimized_prompt、generation_prompt、来源/模型/耗时及参考图映射。Web强制显式启用；既有API默认不变，opt-in返回revised_prompt。
- 图片页后台任务显示优化阶段，仍可继续提交下一任务；“本次提示词”展示原文/优化/实际文本，“继续编辑”回填原始需求。较矮窗口设置区可滚动，避免透明选项遮挡。
- Linux包强制包含新模块和模板；Windows现有递归打包规则已覆盖模板，并补充构建凭据和递归检查，不发布Windows新版本。
- 首轮96项回归中95通过，1项为旧发布测试跨Linux/Windows分支误判；修正测试范围后连同模板打包约束25项通过。新增两项OpenAI opt-in回归通过；真实助手证据outputs/qwen-prompt-optimizer/real-assistant-probe.json。
- 已通过统一build_workbench.ps1/publish_modelscope_update.ps1的linux分支发布0.1.1；213个应用文件、1,441,181字节，source_commit=9c2c4dc1e73bfbe858dde7b6458b1aabe4fb7d07；ZIP SHA256=243f415379dadb4883419b444a7ce8fce7529aac21ebe7a3670811b45aa105fc。
- 复用20261018-linux-1依赖，发布脚本先校验公开依赖，再上传版本包，最后更新updates/linux/latest.json。包和清单匿名下载均逐字节校验通过，记录在release/linux/0.1.1/public-verification.json；未发布Windows或修改Windows latest。
- 包内新模块/两模板/许可证与构建凭据一致，未包含用户配置/模型/环境/生成素材。点击生产左上角检查更新时实例已经失联；不能声称生产已安装0.1.1或已完成本版真实GPU生成。

## 验收

- 图片创作页提交后在后台任务内先优化用户需求，再进入图片生成队列；可继续添加下一任务。
- 按Qwen官方建议处理文生图和图片编辑，中文/英文自然语言描述，保留明确主体、文字、数量、风格、约束和参考图关系，不套用H3字段/时间轴。
- 记录原始需求及优化结果、助手来源和耗时，继续编辑回填原始需求，避免重复优化已扩写的文本。
- 未配置助手或优化失败明确提示并停止本次生成，不把故障伪装为已优化；API显式选择以保持现有调用兼容。
- 测试覆盖协议/意图约束/失败不调用GPU/快照隔离/编辑回填，Linux独立版本经现有更新器安装并验收。
