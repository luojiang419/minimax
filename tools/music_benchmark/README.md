# 中文史诗歌曲模型试听

统一歌词与氛围在 `song.json`。模型来自魔搭公开仓库；下载后校验仓库公布的 SHA-256，完整文件与续传片段分开。源码版本见 `sources.json`，源码保存在本机 `third_party/music/`，依赖覆盖层位于 `runtime/music-python/`，不替换共享环境中的 PyTorch、Transformers 或 ComfyUI。

## 运行

在 `G:/app/minimax` 使用 `.venv/Scripts/python.exe`：

```powershell
.venv\Scripts\python.exe tools\music_benchmark\prepare.py
.venv\Scripts\python.exe tools\music_benchmark\comfy_run.py ace --seconds 180
.venv\Scripts\python.exe tools\music_benchmark\comfy_run.py minimax --seconds 180
.venv\Scripts\python.exe tools\music_benchmark\standalone.py yue2 --seconds 300
.venv\Scripts\python.exe tools\music_benchmark\standalone.py heartmula --seconds 180
.venv\Scripts\python.exe tools\music_benchmark\report.py
.venv\Scripts\python.exe tools\music_benchmark\serve.py
```

单卡串行执行生成。下载可以与生成同时运行。每次生成前检查 8188 队列，空闲时卸载缓存模型，不关闭共享 ComfyUI。独立推理期间不要从其他页面向同一 GPU 提交任务。

试听地址为 http://127.0.0.1:8195/。使用 `serve.py` 的分段传输服务，浏览器可拖动音频进度条；普通 `python -m http.server` 不支持所需的 HTTP Range，不适合此试听页。

`outputs/music-benchmark/` 保存音频、API 工作流、历史、实际设置、结果 JSON 与试听页。技术检查包括完整解码、时长、采样率、声道、峰值、RMS 和非静音；它们不代表主观音乐质量或歌词准确率。不同模型采用统一内容与音乐目标，各模型使用适配其能力的参数。

YuE2 先规划的谱面可能长于指定上限。此次谱面为245.68秒，首轮180秒样本保留；完整版本采用以下命令复用原谱面，避免重新作曲：

```powershell
.venv\Scripts\python.exe tools\music_benchmark\standalone.py yue2 --seconds 300 --score outputs\music-benchmark\yue2-score.abc
```

完整版本保存为 `yue2-full.wav`，首轮 `yue2.wav` 不覆盖。HeartMuLa 根据本轮输入缩小KV缓存，相关实测与原理见 `避坑指南/HeartMuLa-16GB显存首帧停滞与缓存缩减.md`。

HeartMuLa第二版采用同一歌词、新seed与原声交响配器，温度0.9、FP32声音合成30步；原版保留。重现入口：

```powershell
.venv\Scripts\python.exe tools\music_benchmark\standalone.py heartmula --seconds 240 --song tools\music_benchmark\song-heartmula-v2.json --name heartmula-v2-full
.venv\Scripts\python.exe tools\music_benchmark\report.py
```

`--song`指定独立输入，`--name`指定独立产物名称。最新成功版本作为HeartMuLa主播放器，通过“对比上一版”播放原版；实际精度、步数、缓存与输入保存在相应结果JSON中。重新生成与增加合成步数不等于已证明消除噪声，须以试听比较为准。

## 依赖与源码恢复

源码取 `sources.json` 对应提交的 GitHub archive，解压到 `third_party/music/<仓库名>`。覆盖层安装：

```powershell
.venv\Scripts\python.exe -m pip install --target runtime\music-python --no-deps -r tools\music_benchmark\requirements-overlay.txt --index-url https://mirrors.aliyun.com/pypi/simple
```

此覆盖层依赖本项目现有 PyTorch/CUDA 和通用包，并非可独立复制的完整 Python 环境。HeartMuLa 使用 eager 推理与 SoundFile 保存 PCM WAV，避免首次试听依赖 Windows Triton 编译链和额外音频编码器。

YuE2 权重适用其模型许可证；MiniMax Music 3 适用 Community License；ACE-Step、HeartMuLa 的源码和权重授权分别以各官方仓库为准。此次交付用于本机试听对比，没有发布模型或上传生成音频。
