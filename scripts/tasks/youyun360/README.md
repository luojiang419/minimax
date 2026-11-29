# 优云公共模型引用与效果验收

当前服务器为 RTX4090 24GB，复用 `/root/ComfyUI`、6006 端口及既有 Python 3.12。用户已选择“每个模型家族及项目工作流各验证一套正常画质配置”；不同精度和旧版本不重复作为新家族测试。

## 交付入口

远端目录：`/root/minimax-youyun359/outputs/youyun360/`。

- `gallery.html`：图片、可播放视频及逐项检查结论。
- `验收结果.md` / `report.json`：实际运行参数、耗时、prompt_id、输出 SHA256、视觉结论与限制。
- `approved-api/`：只有人工效果检查通过的 API 工作流图。
- `tested-references.json`：通过配置的主模型、编码器、VAE、LoRA/上采样器真实引用位置。
- `project-preset-coverage.json`：项目预设逐项资源核对，明确指定版本缺项；不以其他旧版冒充。
- `artifacts/`：原尺寸作品；`previews/`：图片预览、视频五时间点抽帧和对比总览。
- `inventory.json`：已核对真实文件的注册清单。包含量化变体和功能模型，不能把条目数视为生成模型家族数。

本地同名交付位于项目 `outputs/youyun360/`，完整归档为 `outputs/youyun360/evidence.tar.gz`。

## 使用已通过配置

在服务器上运行，ComfyUI 保持启动且队列空闲：

```bash
cd /root/minimax-youyun359
/usr/local/miniconda3/envs/py312/bin/python scripts/tasks/youyun360/submit_profile.py qwen21 --prompt 'A blue ceramic teapot on an oak table in soft daylight'
/usr/local/miniconda3/envs/py312/bin/python scripts/tasks/youyun360/submit_profile.py h3-sage20 --prompt 'A blue ceramic teapot on a wooden table, gentle camera push-in, quiet room ambience'
```

命令只列出 `approved-api/` 中已通过的配置，使用随机种子生成新作品；可加 `--seed 123` 复现。新的作品和任务记录保存在 `outputs/youyun360-user/` 与 ComfyUI 的 `output/Youyun360-User/`，不会改写本次验收记录。覆盖正向提示词时仍保留图内负向词。图像编辑/图生视频配置中的 `LoadImage` 仍是本轮测试素材；需改变负向词或参考图片时，应在 API 图内修改对应输入。

这些 JSON 是 ComfyUI API 格式，可通过 `POST http://127.0.0.1:6006/prompt` 提交 `{"prompt": <图内容>}`；不是包含画布布局的 GUI JSON。

## 验收与复用规则

正常图片以 1024 为主，MiniMaxImage/HiDream-O1 按原生画布运行；蒸馏模型采用其正常步数，非蒸馏模型采用20–40步。视频采用短片正常采样参数，分别核对可解码性、多个时间点的形体/构图与运动。另有主力图片模型的人物持杯/手部、H3人物行走以及图像编辑与参考视频验证。

`generated` 只表示生成和解码结束，效果结论另列：`passed` 才进入通过清单；`limited`、`blocked`、`incompatible`、`invalid_test`、`failed` 保留完整证据，不能算效果通过。首轮测试工具中 Kandinsky VAE、Mochi 时间步倍率错误均单独记录并用原生配置复核。

模型从现有或优云 `/model` 共享库直接引用，不复制大型权重到系统盘。为此前未挂载的 MiniMaxImage 组件、H3 加速 LoRA 创建独立 `Youyun360/` 符号链接；原失效路径不覆盖，没有替换原有 ComfyUI 或安装额外 Python 包。

本轮结论仅覆盖记录的样例、种子、分辨率、步数和当前设备。新的提示词、长片、4K、并发和未测试的量化/旧版变体需按对应场景验收，不能承诺任意输入都保持同样效果。
