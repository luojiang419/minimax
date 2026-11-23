# Openjutsu工作流来源

- 来源项目：`https://github.com/D3voz/openjutsu`；本机集成源为 `G:/app/Openjutsu-3D`。
- MIT许可见同目录`LICENSE`；此处仅保存工作流与许可，不携带模型、媒体、Next.js服务或Python运行时。
- 工作台通过`app/openjutsu_workflow.py`原生适配简单换人、多角色/双人高质量、物体编辑、范围预览、人脸修复和色彩修复。保留SAM3.1跟踪、Qwen视觉描述、无声视频补静音、逐帧遮罩及H3上下文循环；任务和GPU队列使用工作台服务。
- ComfyUI固定0.43.0，完整核心/节点/Python兼容快照见`scripts/h3-dependencies.json`与`scripts/openjutsu-runtime.json`；模型的来源、大小及SHA256见`scripts/openjutsu-models.json`。
- 局部编辑额外适配`components/object-placement.tsx`与`lib/object.ts`的画笔、橡皮擦、RLE蒙版关键帧、放置框插值和对象跟踪；原生实现见`desktop-workbench/src/clone-center/region-editor.js`与`app/openjutsu_region.py`，沿用本目录MIT许可（Copyright (c) 2026 D3voz）。增加撤销重做及工作台草稿恢复。
- 上游的蒙太奇人物审核、从图片生成/重布光等编辑器仍留作来源，不宣称已接入当前页面。
