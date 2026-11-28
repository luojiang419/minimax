# 重构视界局部编辑移植

来源为 `luojiang419/SHIYIN-AI` 的实际运行版本（2026-11-26 快照）。原始文件路径和 SHA-256 见 `UPSTREAM.json`，许可见 `LICENSE-SHIYIN-AI`。

前端完整模块位于 `desktop-workbench/src/image-studio/atlas/`，同步副本位于 `web/image-studio/atlas/`。包含原版标定画布、蒙版编辑、图层、生成版本、历史、快捷键和文本编辑器。工作台原入口通过 `local-edit.js` 打开独立 iframe；`minimax-host.*` 和 `minimax-bootstrap.js` 只负责宿主地址、缓存隔离、返回保存、结果回传以及窄屏面板适配。

后端保留原版文档、草稿、蒙版、候选、图层合成和历史协议。`app/atlas_workbench.py` 将路由放在 `/api/image-studio/atlas`，使用现有图片浏览器会话；工程、引用及产物按用户隔离保存在图片目录的 `atlas/` 下。源码中的后台任务沿用 `copy_context`，保证后台推理和合成也使用提交者的目录。

图片生成调用现有 `ImageStudio.create` 和 GPU 队列，助手沿用工作台共享配置。内部生成裁片保留记录，但不显示在主任务栏与作品库；最终合成结果自动保存为普通图片作品，重新打开结果可回到原编辑工程。本地模型通过 `app/atlas_generation.py` 接收干净原图和用户内容参考，蒙版与编号定位图保留在提交包和后端回填中，不送入生成模型。

SAM 使用原版固定 revision 首用补齐并缓存，交互蒙版使用 CPU，避免占用 H3 与图片生成的显存。Python 依赖优先复用工作台运行环境和既有依赖补齐程序，不内置模型或完整运行时。工程与输入输出默认永久保留，不执行原宿主的自动过期回收。

原有局部编辑 API 继续保留。发布检查保留旧实现的检查，并增加原版移动、角点缩放、聚焦和 Delete 删除的等价实现检查，禁止只复制入口或遗失配套模块。

验证入口：

```powershell
python -m pytest tests/test_atlas_workbench.py tests/test_image_local_edit_browser.py tests/test_image_local_edit.py tests/test_image_studio.py -q
```

浏览器验收使用真实 HTTP、原版前端和持久化接口；生成结果采用确定性模拟推理，检查最终像素、作品保存和用户隔离。实际 SAM CPU 加载单独验证。正式打包仍须通过项目的累计能力、H3 依赖及实际包内回归检查。

## 本地模型的编辑适配（2026-11-26）

原 API 适合的蒙版/编号多图协议不能直接套给本地 MiniMax / Qwen。已在真实历史任务 `d841947ca786/group-01/candidate.png` 观察到模型把 SLOT 编号与边框画回照片。保留上游 UI、蒙版、坐标、合成与原 API 调用方式；单区和分组生成额外冻结 `edit_contract`，记录区域、真实参考索引与原始修改要求。工作台适配层据此重建模型请求，生成正文不包含内部编号或协议 JSON。

MiniMax 按 `<Picture N>` / `<Subject N>` 表达源图与目标状态，Qwen 单图使用自然指代、多图按 `<imageN>` 明确编辑底图与属性来源；每个区域的用户参考编号单独重绑，用户引号内的画面文字保持原样。已启用的工作台助手使用已有官方 PE 模板看干净素材改写，失败时停止提交，不偷偷换模型或回退长协议；未配置助手时仍可用确定性的模型适配指令。实际提示词和素材 SHA-256 保存在生成尝试目录的 `generation-prompt.txt`、`generation-inputs.json`。旧版已准备任务缺少结构化合同时提示重新提交，工程和历史不删除。

官方依据（核对日期 2026-11-26）：

- MiniMax 编辑规范：https://github.com/MiniMax-AI/MiniMax-H3-Image/blob/main/skills/h3-image-prompt-writing/references/edit-en.txt
- MiniMax 官方 PE 模板：https://huggingface.co/MiniMaxAI/MiniMax-H3-Image-PE/blob/main/prompt/edit/task_prompt.txt
- Qwen2.1 编辑规范：https://github.com/QwenLM/Qwen-Image-2.1/blob/main/prompt_rewrite/prompts/system_prompt_edit.txt

`UPSTREAM.json` 继续表示原始引入快照；上述编辑合同属于工作台适配改动，不把修改后的文件冒充原版哈希。

纯改色任务按组使用原蒙版，不扩大为整个人物重构；同一提交中混合改色与换大衣时分别处理。大衣 / 长裙等轮廓扩展任务保留原上下文。局部裁片回填的上下文边缘向内融合；纯改色还保留输入和结果都为亮中性色、且连通裁片边缘的原背景，避免模型将灰背景改白产生矩形补丁。明确改为白 / 灰等中性色时不启用这条背景保护，防止削弱用户要求。

补齐自动蒙版的语义：通用“衣服 / 服装”识别为整套服装，“鞋子”识别为鞋履，不再退化成矩形范围；鞋履定位明确排除袜子，整套服装排除皮肤和配饰。旧版因词汇缺失而生成的自动矩形蒙版不再复用，提示重新预览；用户已手绘的蒙版继续保留。
