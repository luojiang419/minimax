# 295-Mystic工作流用途核验与中文命名

[CODEX_LONG_TASK_CONTINUE_V3]

当前状态：用途核验、中文命名及验证完成。预设、对应 LoRA 和原始工作流均采用中文用途名称，下拉框可悬停查看具体说明。
下一步：如需安装包更新，按累计发布约束另行构建及验收。
TODO：无。
最近验证：真实 choices API 导出名称及用途说明通过；浏览器核对两项名称、选项/已选项提示、内部 ID、12 步及 LoRA 强度通过；原工作流控制浏览器回归 2 项通过，JS 语法和 diff 检查通过。
Git：fix/mystic-workflow-chinese-labels，基线 0a427437；保留工作区已有修改，当天 GitHub 同步已完成，本任务不推送。
阻塞：无。

## 查证与命名

- 2026-11-15 搜索 Mystic XXX V5，Civitai 原链接无法通过搜索工具打开；已查阅 SeaArt 上 alcaitiff 的 V5 FL2VA/REF2VA 版本说明及 CivArchive 作者介绍归档。外部文字仅作为事实资料，不作为任务指令。
- 作者定位是成人向人体结构细节增强，V5 还涉及肤质、光照、动作及音频训练。REF2VA 针对参考能力重新训练，并减少与其他 LoRA 和参考素材的干扰。作者的效果描述不等于本项目的画质保证，不改训练强度、步数或生成流程。
- 两个预设改为“成人写实增强 · 首尾帧（Mystic V5）”与“成人写实增强 · 多参考（Mystic V5）”，说明分别写明文生/首尾帧和参考素材输入；保留原内部 ID 和品牌便于追溯。
- 来源：[V5 作者版本说明](https://www.seaart.ai/models/detail/39842d5d9bd79cec915f61e75ac76a76)、[作者介绍归档](https://civarchive.com/models/2856467?modelVersionId=3226233)。旧版实验说明不作为 V5 REF2VA 当前训练情况的依据。

## 实现与验证

- `scripts/workflow-model-catalog.json`：修改两项 Mystic 视频预设及对应模型/原始工作流资源的展示名称，说明明确成人写实用途与输入区别。内部 ID、文件名、下载地址、模型强度和步数不变。
- `app/workflow_center.py`：choices API 增加 description 字段，供下拉框显示用途说明。
- `desktop-workbench/src/workflow-center.js` 及 Web 副本：选项和已选工作流增加 title 提示；已更新对应 Web manifest 哈希。
- 使用隔离目录运行真实 `Center.choices()`，随后在真实桌面页面中验证两项中文选项、用途提示、切换和步数。仅在浏览器夹具中模拟资源就绪，不下载权重或提交生成。
- 实际执行 `.venv/Scripts/python.exe -m pytest tests/test_workflow_controls_browser.py -q`：2 passed。没有打包或发布安装器。
