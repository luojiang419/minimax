[CODEX_LONG_TASK_CONTINUE_V3]

# Qwen2.1图片提示词AI优化

状态：全部完成；已随Linux0.1.3在原服务器上线，真实文生图、带图编辑及原文回填验收成功。
下一步：后续功能继续使用Linux独立更新通道；没有遗留验收项。
TODO：无。
最近验证：相关回归合计99项通过；真实生产API先调用deepseek-flash再执行ComfyUI生成，文生图和编辑均completed；Comfy历史node4文本与generation_prompt逐字一致。Web提示词审阅及继续编辑原文回填通过。
Branch/Commit：feat/node-monitor-and-clone-parity；实现9c2c4dc；Linux升级及缓存修复075a9b2/e6e9ba2；当日Git同步已检查，后续仅本地提交。
阻塞：无；用户确认开机后已恢复连接，更新及生成完成。只在当前聊天实施，未向其他聊天发送消息。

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

## 恢复开机后的实际验收

- 服务器恢复后，经180任务更新器真实0.1.0→0.1.2→0.1.3，包含完整图片优化实现；213应用文件与构建哈希一致、助手/Key配置哈希保留。最后运行版本0.1.3，先前失联阻塞已解除。
- 生产API创建两个明确的自制验收任务，512×512、4步、seed1811337，不使用用户素材。文生图4d7927ff2a3d483f9f6bf364d1d43c1b：红杯“春日限定”，助手A01/deepseek-flash按官方t2i模板改写英文并保留中文字，优化22.65秒、一次成功，图片25e69c1a60a14b38b8f305fcf11bd664。
- 编辑f78700918e5a43c3b13db916b2a11bd6：使用上述自制图片，将杯子改为蓝色并保持文字/背景。助手收到图像，vision=true，按官方edit模板输出中文，优化3.88秒、两次尝试成功，图片92f5449b23384aa9abdfbe6b174e7d0e。
- 两任务均真实GPU完成；读取各自Comfy history，node4 inputs.prompt与持久化generation_prompt逐字一致，含优化结果及指定“春日限定”；证据production-graph-verification.json及两个production-{jobid}.json，位于outputs/qwen-prompt-optimizer/。低步数用于链路验收，不作最终画质评价。
- Web实际查看两种模式的“本次提示词”，确认来源/模型/耗时、原文及优化结果；编辑任务点击继续编辑后回填原始需求及原始参考图，避免再次扩写已优化文本。截图production-prompt-dialog.png、production-edit-prompt-dialog.png、production-edit-result.png。
- 首次尝试从新浏览器页提交时，既有跨窗口队列锁拒绝添加，未产生重复任务；因此生成任务经生产API创建，Web承担结果审阅及回填验收，没有绕过已有付费提交锁或修改锁逻辑。
- 两条自制验收任务及图片/参考图已从任务列表清理，记录及素材可从服务器outputs/runtime/qwen181-validation-20261018恢复；只按上述两个明确ID操作。既有两张图片及原始配置哈希核对保持，API/Comfy未因清理重启。清理证据production-cleanup.json。

## 验收

- 图片创作页提交后在后台任务内先优化用户需求，再进入图片生成队列；可继续添加下一任务。
- 按Qwen官方建议处理文生图和图片编辑，中文/英文自然语言描述，保留明确主体、文字、数量、风格、约束和参考图关系，不套用H3字段/时间轴。
- 记录原始需求及优化结果、助手来源和耗时，继续编辑回填原始需求，避免重复优化已扩写的文本。
- 未配置助手或优化失败明确提示并停止本次生成，不把故障伪装为已优化；API显式选择以保持现有调用兼容。
- 测试覆盖协议/意图约束/失败不调用GPU/快照隔离/编辑回填，Linux独立版本经现有更新器安装并验收。
