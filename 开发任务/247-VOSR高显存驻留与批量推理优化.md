[CODEX_LONG_TASK_CONTINUE_V3]

# VOSR高显存驻留与批量推理优化

状态：候选优化代码已完成，19项CPU/FFmpeg回归及Ruff通过；真实GPU短片对照尚未取回完整结果。用户确认云节点已关机，要求记录后续继续；当前不再启动GPU任务。
下一步：节点重启后先只读取回outputs/runtime/vosr247已有结果，确认是否已完成，再做画质/显存/速度判断；通过后才部署到生产入口。
TODO：读取真实GPU对照结果；像素/视觉/帧率音轨检查；必要调优；补齐节点GPU交接；空闲时部署和正常入口回归；同步主目录源码。不要恢复已取消的solo191956全片计时。
最近验证：python -X utf8 -m pytest tests/test_vosr_gpu_profile.py tests/test_vosr2.py -q →19 passed；Ruff通过。最后一次实际GPU状态为candidate 6/12帧、22.044秒、无其他VOSR进程；最终候选耗时、峰值显存及像素差异未读取，不能宣称实际加速已验证。
Branch：perf/vosr-gpu-residency；隔离工作树D:/data/codex/work/node-upscale245/minimax；候选源码提交f74da27，后续接力说明见本分支HEAD，未推送。当日GitHub已检查，不重复fetch/push。
阻塞：云节点公网404且SSH拒绝；用户答复“关机了，等下重启”。本轮源码未部署生产、未同步G:/app/minimax运行源码、未重建桌面EXE或发布升级包；G主目录仅同步本任务文档/恢复材料。

## 约束与验收

- 保留原模型、bf16/fp32精度、512px分块、64px重叠、噪声与融合顺序，不用放大分块改变画面来换速度。
- 大显存路径让DiT/VAE/DINO常驻GPU，批量处理同尺寸分块；颜色对齐与像素量化尽量留在GPU。
- 小显存继续兼容省显存路径；根据实际空闲显存选择批量，OOM只缩小批量，不降低输出尺寸或省略帧。
- 验证同片相同帧、帧率、音轨、解码、像素差异与显存峰值；只报告实际测得速度，不用显存占用本身冒充加速。
- 当前节点的旧超分入口缺少仓库已实现的GPU锁/同步卸载；部署时补齐必要交接，保留节点其余差异。


## 当前实现与暂停点

- 已实现可选DiT/VAE/DINO驻留、DINO/DiT同尺寸分块批处理、VAE分块批处理、GPU颜色对齐及GPU量化；512分块/64重叠、dtype、噪声和融合顺序保留。按实际总量/空闲量自动选模式，48GB且空闲>=32GiB时DiT批量24/VAE批量4；小卡或显存紧张继续低显存。OOM逐帧缩小批量，最终可退回卸载模式，不降尺寸或省帧。
- 初轮17项CPU/FFmpeg回归通过；追加OOM保帧和最终回退用例后共19项通过，Ruff通过。原全局测试首轮因镜头生成清单CRLF字节不符失败，按既有生成器恢复规范LF后通过；新代码数学测试本身首轮已通过。原G:/app/minimax/.venv被其他工作清理，本轮使用全局已配置Python，不安装新依赖。
- 候选隔离于/root/minimax-node/outputs/runtime/vosr247/candidate；baseline为节点生产源码快照；12帧样片768×1344，原H3-142前0.5秒。生产源码尚未替换。benchmark.py、status.json、benchmark.log在同目录。
- 原验证后台PID205629被用户“正在生成视频，等待视频生成”要求暂停，只终止其专属进程组；当前用户H3任务971be0cb/Comfy77e5e819正常运行。暂停记录paused-for-video.json，status.phase=paused_for_user_video。
- 恢复时检查有无baseline/candidate样片及结果，不复用已有成品计时；如已有完整baseline需保留记录、另设新轮目录。等待Comfy执行/待执行、API视频/克隆活跃任务、VOSR worker均空闲后再取GPU锁，不能清理正在生成的模型。


## 本轮代码文件与兼容设计

- `app/vosr_worker.py`：新增select_runtime_profile；自动模式依据总显存和空闲显存选择驻留/批量。48GB且空闲>=32GiB时24个DiT/DINO分块一批、VAE批量4；24GiB以上且空闲>=12GiB允许驻留，低显存保持原模式。内部环境变量MINIMAX_VOSR_MEMORY_MODE可取auto/low_memory/resident，用于对照和恢复，不新增用户界面参数。
- `third_party/vosr2/loader.py`：GPU驻留可选，按组件首次加载后保留；use_low_memory可完整卸回CPU供OOM回退；原加载默认值保持兼容。
- `third_party/vosr2/inference.py`：视觉特征和DiT分块按批处理，仍按原坐标/权重顺序融合，整帧噪声不变；高显存模式颜色对齐在GPU，供worker在GPU量化后再传8位像素给FFmpeg。
- `third_party/vosr2/tiled_vae.py`：同尺寸分块批量编码/解码，按原图批次拆回并保持Gaussian融合顺序。
- `third_party/vosr2/UPSTREAM.md`：记录本地高显存适配，保留上游来源/许可。
- `tests/test_vosr_gpu_profile.py`：覆盖48GB/小卡/空闲不足选择、驻留避免反复卸载、VAE批次保序、DiT/DINO批处理数学一致性。
- `tests/test_vosr2.py`：真实FFmpeg流式管线新增模拟OOM两级缩批/最终卸载回退，确认同一帧重试、全帧保留、音轨和fps不变。

## 实际GPU对照阶段与中断详情

1. 样片是H3-142（768×1344）的前12帧/0.5秒，取自同一原片。baseline复制节点生产版源码；candidate复制本轮四个运行源码，使用相同公共模型和精度。
2. 初次后台205629因用户正在生成视频而暂停，仅终止验证进程组；等待视频971be0cb/克隆5256c8f833d44707a9ec7c3e300965c3完成后，确认Comfy/API/克隆/VOSR均空闲。
3. 恢复后台PID210200，worker候选PID210936。最后成功读取status：phase=candidate、6/12帧、22.044秒、percent49、other_vosr_pids为空。按脚本流程baseline应已完成并保存baseline-result.json，但其数值没有取回。候选之后可能已完成，也可能被关机中断；不能猜测。
4. 随后SSH端口拒绝连接，公网两个接口均404；凭据文件mtime未变。用户明确确认关机，等下重启。没有自动开机、修改云端生产源码或重启其服务。
5. GPU测试启动后运行逻辑未更改；本地只修正inference.py的说明注释及扩充测试。恢复比较文件哈希时须识别这项注释差异；可用AST无位置信息对比确认逻辑一致，不能盲目忽略其他差异。

## 后续继续：先读结果，避免重复任务

唯一接力入口就是本文，不另建进度文档。需使用工作树`D:/data/codex/work/node-upscale245/minimax`、分支`perf/vosr-gpu-residency`；先核对Git实际状态，再继续。

持久恢复材料在 `G:/app/minimax/outputs/vosr247/`：

- `handoff_scripts/inspect-resume247.py`：只读检查公网、SSH取回status/JSON结果和日志，不会启动GPU、部署或重启服务。
- `handoff_scripts/node224_ops.py`和已知主机指纹：恢复用的无密钥连接代码；凭据仍只从`G:/app/minimax/DOC/服务器2.txt`读取，不输出密码、不复制凭据正文。若重启后SSH入口变化，由用户更新同一凭据文件。
- `handoff_scripts/stage-vosr247.py`、`start-benchmark247.py`、`wait-user-video247.py`：本轮实际脚本快照。不要直接重复运行stage/start；它们是首次阶段脚本，节点上已有目录和任务。
- `last-observed-validation.json`：节点断开前最后成功读取的真实状态。
- `candidate-source-hashes.json`：当前工作树候选运行源码及测试SHA，用于接力核对。

节点恢复后第一条建议命令（不会生成）：

```powershell
python -X utf8 G:/app/minimax/outputs/vosr247/handoff_scripts/inspect-resume247.py
```

随后按结果处理：

- 若`benchmark.json`、`baseline-result.json`、`candidate-result.json`完整，先下载baseline-12f.mp4/candidate-12f.mp4，检查双方都是12帧/24fps、1536×2688、音轨存在、完整解码。比较结果中的runtime_profile、峰值allocated/reserved、总时间与去除首帧后的steady_seconds_per_frame，以及OOM回退记录。
- 以相同帧检查全画面与脸部ROI（2×坐标x96/y192/w768/h512）的PSNR/SSIM及视觉差异。初始验收目标为PSNR>=40dB、SSIM>=0.99；若未达标先查原因，不直接降低门槛或宣称画质不变。
- 若候选不完整、状态failed或有残留进程，先按run.py路径及PID创建时间识别所有者。不要把旧成品作为新计时，也不要删除原始失败日志；后续验证另设round2目录或明确记录仅补跑缺失阶段。刚关机时PID可能变化/复用，不能照旧PID盲目kill。
- 每次GPU验证前先确认Comfy执行/待执行、API视频、克隆、VOSR worker为空；取共享GPU锁；同步卸载Comfy缓存；计时不含排队和缓存卸载。默认只跑短样本，不自动重启已取消的全片solo。

## 验证通过后部署的必要项目

- 先备份节点四个运行源码（worker、loader、inference、tiled_vae）并核对SHA，原子替换；新worker会导入新代码，已运行进程继续使用旧内存代码。不要改公共权重和依赖包，不递增正式版本或发布升级通道。
- 当前节点`app/upscale_task.py`仍是旧版，缺GPU锁和同步缓存交接；`app/gpu_scheduler.py`也缺仓库已有release_local_models_for_auxiliary。当前工作树已有经过任务233验证的实现，应以最小补丁补齐节点，不整文件覆盖其其他改动。
- 节点`app/clone_center.py`的gpu_work仍调用异步free_memory；需按当前仓库方法最小替换为共享同步交接，保留此前助手取消质检及其他节点差异。
- 仅在用户队列全部空闲时重启minimax-api以加载交接函数；Comfy不用重启。正常HTTP超分入口补跑短片，确认输出profile为resident、无并行/无丢帧/OOM降尺寸，记录速度及峰值。已有超分成品缓存会直接返回，验证必须用独立短片文件名。
- 确认后再以git apply --check方式同步G主目录本轮源码，保护其尚未提交的助手入口等改动。此时才可对用户报告云端优化已生效；目前仅候选代码完成，不应称已上线。
