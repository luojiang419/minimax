# 深度视频提取

[CODEX_LONG_TASK_CONTINUE_V3]

深度视频提取已接入正式工作台的「影视工具箱」。页面复用克隆中心的 Video Depth Anything 推理与后处理任务，提供 Small、Base 两个模型选项。

## 源码预览

从项目根目录执行 `python prototypes/depth-video-tool/preview.py --port 63078`，在 Codex 内置浏览器打开 [深度视频提取](http://127.0.0.1:63078/?page=depth-video)。预览运行正式工作台后端，测试任务和作品保存在 `.tmp/depth-video-live`。可导入项目样片 `prototypes/clone-center/assets/sample.mp4`。

- 导入原片，选取 2–15 秒区间并提取。原片、深度视频和双画面对比共用播放进度。
- 提取后调整右侧参数，再点「应用参数」生成新版视频。后处理复用已有的原始深度数据。
- 在结果栏使用「保存到作品管理」或「发送为视频参考」。两者都使用当前已应用的结果。

## 验收记录

- 使用 Video Depth Anything Small FP16 在 RTX 3060 上推理 2 秒样片，得到 960 × 506、24 fps 的 48 帧深度视频。
- 浏览器端验证了调参输出变化、原始深度数据复用、重复保存只有一条作品、作品实际回放，以及结果加入视频创作的参考素材区。
- 本次实际推理覆盖 Small 的专业模式。Base、人像模式与人物遮罩尚未实跑。
