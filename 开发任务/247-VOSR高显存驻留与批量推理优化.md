[CODEX_LONG_TASK_CONTINUE_V3]

# VOSR高显存驻留与批量推理优化

状态：双引擎GPU优化、最新H3-150全长实测及三路同步拼版均已完成。总览与局部细节两份完整对比视频已输出并验收。
下一步：用户可观看outputs/vosr247/latest-h3-150-20261029/comparison内的总览及细节视频；无待处理任务。
TODO：全部完成；原片、两种超分成片和两份拼版均保留，未重新生成或修改服务器。
最近验证：同一H3-150（1344×768、212帧/24fps、8.833333秒），Real全片120.810秒、GPU采样均值69.35%；VOSR全片552.599秒、均值92.22%；峰值均100%、无并发污染/监控错误/OOM回退。两成片2688×1536、212帧、音轨/全片解码/同帧视觉/公网206通过。47项源码回归沿用前一轮，本轮只做完整生成验证。
Branch：perf/vosr-gpu-residency；隔离工作树D:/data/codex/work/node-upscale245/minimax；候选f74da27，最终提交见本文件所在提交。主目录9项源码/测试同步，未推送。
阻塞：无。使用用户指定DOC/ssh - 副本.txt仅解析连接字段；节点hostname/GPU UUID均与新公网一致。未重建桌面EXE或发布升级包。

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

## 2026-10-29 继续双引擎 GPU 验证

- 用户指定当前入口：`https://uu825539-793130d90b2c.weste.seetacloud.com:8443/`。不沿用旧westd/westc实例域名作为当前目标。
- 实际GET `/api/node-info`、`/api/status`、`/api/resources`、`/api/runtime-health`均200。节点RTX4090、48GB，驱动595.71.05；API/Comfy均Torch2.12.1+cu130、CUDA13.0、bf16=true。GPU UUID为GPU-99b7dbea-af95-392f-ed41-33767659828c。采样时GPU0%、显存约0.4GB，H3队列running/queued均0；这只证明环境可见和节点空闲，不代表两种超分已通过本轮GPU验收。
- 公网接口证据保存在`outputs/vosr247/resume-20261029/`，未执行新的超分POST、切换默认引擎、部署源码或重启服务。`/api/upscale-settings`404，不能据此判断当前默认引擎。
- 两组既有SSH入口TCP连接均超时，未尝试猜测端口、未输出凭据。旧基准结果尚未取回；不能把旧最后6/12帧进度当完成或本轮计时。
- 已核对隔离工作树仍为`perf/vosr-gpu-residency`，HEAD原为fc55973（候选f74da27）。主工作区大量其他任务改动保持原样。
- 候选定向回归最终19/19通过，5.67秒。初轮18/19，原因是desktop-workbench/src/shot-model-manifest.js为CRLF，而发布约束按生成器LF字节比对；确认只有换行差异后按既有生成器规范化，未修改清单内容/URL/哈希。误先处理的web同名文件已恢复原换行格式；无源码内容差异。
- 扩展检查曾为27通过/3失败：上述清单换行1项（已解决）；Real-ESRGAN两项因本机全局Python缺少spandrel、在CUDA预检前导入失败。未安装本机额外依赖，不将其判为云节点GPU故障，也不声称这两项已通过。候选19项回归不依赖spandrel。
- Real-ESRGAN现有实现128px分块，每块推理后将浮点结果传CPU再量化；VOSR旧实现有子模型卸载与CPU颜色对齐。均需新节点实际运行与利用率监测后判断瓶颈；显存占用或device字段不足以证明GPU持续高效工作。
- Git当日检查：共享当前分支无upstream、无明确自动推送分支；不联网fetch/pull/push，已记录当日检查日期。下一轮继续本文件及已有候选分支；无需另开测试会话或恢复已取消solo全片。

## 2026-10-29 双引擎实测与部署进行中

- 已取回旧基准完整结果；旧baseline63.270秒、候选39.349秒。新节点重新验证baseline61.810秒、稳态4.5077秒/帧，不能混用不同节点总时长作为加速倍数。
- 当前GPU UUID与公网一致，正常运行4090/48GB。VOSR单块常驻样本稳态2.5028秒/帧、峰值分配4546620416字节，CUDA采样99–100%、约400W。该轮总57.011秒包含第一次模型文件冷加载，首帧28.203秒；后续正式入口另外计时。
- 原24/4批量候选脸部SSIM0.989875未达门槛；1/4方案0.990203达标但稳态2.5972秒/帧，没有优于1/1方案。因此自动模式采用1/1单块顺序，启用模型常驻、GPU颜色/量化，保留内部批处理能力及OOM回退。最终1/1相对当前baseline全画面PSNR48.171134dB/SSIM0.994004，脸部46.155512dB/0.993327。
- Real旧版同源12帧39.586秒、GPU采样平均41.2%/峰值63%。新方案保持128px块/16px上下文及原裁边，按相同形状批量16推理、GPU量化/拼帧、只传回整帧8位像素；空闲显存不足减少批量，OOM仅缩批重试同一块。
- Real候选12帧10.672秒，稳态0.5117秒/帧，CUDA峰值分配894907392字节，GPU峰值100%，无OOM回退；画面PSNR47.425199dB/SSIM0.992619，脸部45.402418dB/0.991457。总时长含加载，不把峰值或只采推理阶段的占用称整段平均。
- 47项定向测试通过（包括Real裁边/像素/OOM、VOSR批处理/流式音轨与OOM、锁和CUDA拒绝CPU回退）；改动文件Ruff通过。此前扩大到第三方整个模型目录的Ruff发现原有swiglu_ffn.py未使用torch导入，未改无关上游文件。
- 已最小化部署worker/loader/inference/tiled_vae和GPU交接三文件，随后单独部署Real helper及upscale函数；其余节点差异保留。备份及哈希位于outputs/runtime/vosr247/deployment-20261029和real-deployment-20261029。仅空闲时重启API两次，Comfy PID1711始终不变，默认engine=vosr2未修改。
- 正常入口后台脚本normal-entry.py/PID8105：Real走upscale_saved_video显式引擎设置，VOSR走真实POST /api/upscale后轮询；独立样本gpu-validation247-20261029.mp4，不复用旧成品，完成后测试文件归档到runtime，不留用户作品列表。

## 最终验收与交付

- 正常入口全部完成，结果`outputs/vosr247/resume-20261029/normal-entry/result.json`；Real显式settings走`upscale_saved_video`，VOSR通过真实HTTP任务`a2ab981f-d724-47ea-ad65-fb9472035358`完成。GPU全阶段平均采样Real40.94%/VOSR74.08%，各自峰值100%；加载和编码包含在均值中，不声称全程100%。
- 两成品与此前画质验收候选SHA完全一致。Real SHA `63863a16b26b68bda6b386f9baf8ed0ca0e19ad6ac0db5263ca7376f507dee0c`；VOSR SHA `3d4d7547bbca353b7a891c7dcab76e96d34eecc0c3b7f9e6c36994ad9389e3dc`。因此已测PSNR/SSIM也适用于正式入口成品，无需重复计算。
- 12帧/24fps/0.5秒，原片768×1344，两成品1536×2688，音轨保留、FFmpeg全片解码成功。样本原有音轨仅0.096秒，输出保持该音轨长度；不把此样本描述为完整15秒音画同步验收。原片SHA前后不变。
- 人工查看同帧全画面与脸部ROI四栏对照`normal-entry/visual-review.jpg`，无黑帧、错位、裁边或明显重绘。画质指标达到预设PSNR>=40dB/SSIM>=0.99；并不声称逐像素相同。
- 主目录9项源码/测试已通过`git apply --check --ignore-space-change`后同步，并逐项按规范化文本核对与隔离候选完全一致。首次check因Windows工作树换行上下文失败，未修改文件；忽略上下文换行后检查/应用成功，保护其他用户改动。
- 测试文件source/Real/VOSR已移动归档至远端`outputs/runtime/vosr247/normal-entry`，本机保留完整媒体与验证脚本；输出作品目录无gpu-validation247测试文件。未覆盖任何用户视频。
- 收尾现场：无本次worker或验证脚本残留；Comfy执行与等待队列均空；GPU0%/396MiB；API8004、Comfy1711运行。公网/api/status返回200、ready=true，用户默认engine=vosr2保持。
- 新增避坑条目记录搬运瓶颈、批量数值偏差、短样本计时和峰值/均值区别。未新增模型、Python运行库或发布依赖包；未改正式版本、EXE及更新通道。

## 追加：最新H3-150完整实测

用户要求使用最新生成的视频进行实际验证。固定最新clone任务e191c1e5907845e3859544899643fea8的final/original_video，即本地H3-150-LWai-20261029-093610.mp4；H3-149是同任务未裁剪的raw_h3_video，不作为本次原片。H3-150为1344×768、212帧/24fps、8.833333秒，原音轨8.8秒。源SHA及独立输出路径见outputs/vosr247/latest-h3-150-20261029/selection.json。开始时两种目标文件均不存在，禁止复用旧成品计时，也不随等待期间新任务改变原片。不会重生成H3，不恢复此前已取消solo全片。

全长后台已启动：父进程23528，脚本/root/minimax-node/outputs/runtime/vosr247/run-full-h3-150-20261029.py；状态/各引擎结果/GPU采样保存在同层latest-h3-150-20261029目录。恢复只读status.json、realesrgan-result.json、vosr2-result.json和result.json；本地poll.py可安全读取并取回结果。不得重新启动同一路径或删除现场。最后观察Real171/212帧、97.037秒、并发污染/监控错误均0；此为中途数据。

Real全片已完成：120.810111621秒，稳态0.520021147秒/帧，212帧、2688×1536、CUDA批量16、无OOM回退、decode_ok=true。成品已下载到outputs/vosr247/latest-h3-150-20261029/realesrgan-2x.mp4并核对远端SHA。VOSR最后32/212帧、100.838秒；监测GPU99%/6091MiB/413.42W，并发/监控错误0。此VOSR中途数据不作为完整耗时。

## H3-150完整实测最终交付

- 两引擎完整推理及成片验证完成，无缓存复用；Real120.810111621秒（2分0.81秒）、稳态0.520021147秒/帧；VOSR552.599396401秒（9分12.60秒）、稳态2.495549582秒/帧。总时间包含各自入口的导入、模型检查/加载、GPU锁/缓存交接、推理和编码，不含后续独立媒体验收；没有重生成H3，也不宣称这是另一份15秒视频的耗时。
- Real GPU批量16/GPU量化，峰值分配894907392字节；VOSR为resident/keep_models_loaded=true、DiT/VAE批量1/1、gpu_pipeline=true，峰值分配4546620416字节。两者均无OOM回退。
- GPU采样按各引擎started_at/finished_at窗口筛选：Real55个样本、均值69.35%、中位75%、峰值100%、峰值功耗310.95W；VOSR256个样本、均值92.22%、中位99%、峰值100%、峰值432.27W。采样包括加载和编码；非逐内核累计测量。Real阶段整卡显存峰值包含交接前Comfy缓存，不可称为Real模型峰值。
- 监测并发污染0、监控错误0。完整记录在本机outputs/vosr247/latest-h3-150-20261029及远端outputs/runtime/vosr247/latest-h3-150-20261029；status/result、各引擎result、GPU采样、selection、launch、脚本均保留。
- 原片SHA仍为f6acc69f8562aa17e26d8a7bce4b7c91d889596507abcdff21487e70df844d44。Real成品SHA b7a52314f979acca24b6bd1e42a369b74ec286328c23def805e9e767f9375d55，20137345字节；VOSR成品SHA e24c0c64060cf14833e7b859c412a3ac67f85c5b13408a924d50a659114081cc，18713548字节。本机下载后均与远端SHA一致。
- 三路均212帧/24fps，视频8.833333秒；两超分2688×1536，原片1344×768。全片视频/音频解码通过，音轨长度保持在原片8.8秒±1帧。VOSR的AAC转ADTS后SHA与原片完全一致；Real按既有管线重编码AAC，不声称音轨码流完全一致。
- 人工复核0/2/4/6/8.5秒全画面对照及2秒同源ROI，人物动作/场景切换对齐，无新增黑帧、裁边或时序错位。原片已有左右黑边保留；Real更强调轮廓，VOSR更平滑，未将模型结果说成逐像素保持原片。截图full-contact-sheet.jpg与detail-contact-sheet.jpg随证据保存。
- 本机完整媒体original.mp4、realesrgan-2x.mp4、vosr2-2x.mp4均保留。服务器成品分别为原文件stem加-2x.mp4和-vosr2-2x.mp4，公开Range请求均206、video/mp4且ftyp正确，可直接播放/下载。
- 收尾无本次worker/验证父进程残留，Comfy执行/等待队列为空，GPU0%/646MiB。原片和用户其他任务/配置保持；没有再次部署代码或重启服务。

## 追加：H3-150三路同步拼版

用户要求拼版对比。使用本轮已验收的original.mp4/realesrgan-2x.mp4/vosr2-2x.mp4，完整212帧/24fps；固定列顺序原片、Real、VOSR。上方统一896×512全画面，下方同源2×ROI（原坐标x384/y80/w448/h256，2×坐标x768/y160/w896/h512），仅原片细节作bicubic放大。只使用原片一份AAC音轨copy。计划输出2688×1120总览及2688×560细节版，先2秒静帧确认，再完整渲染/解码/音轨及同帧检查。输出目录outputs/vosr247/latest-h3-150-20261029/comparison，未重新运行超分。

### H3-150拼版最终交付

- 总览`comparison/h3-150-three-way-upscale-comparison.mp4`，2688×1120，23523181字节；上方三路完整画面896×512，下方同一位置原生2×细节896×512；列顺序固定原片/Real-ESRGAN/VOSR 2.0。
- 独立细节`comparison/h3-150-three-way-upscale-detail.mp4`，2688×560，11415339字节；由同一未压缩过滤图分支直接编码，未从总览再次压缩。只有原片细节作bicubic 2×显示放大，两个超分结果细节为原生像素。
- 两份均212帧/24fps/8.833333秒，完整视频音频解码成功，单份原片音轨copy。AAC转ADTS后SHA与原片相同，均85acac7469af634d07e48e1e7aa2d93b6b5217ea81f9c977eea57e5d4a871e7b。
- 上方各列逐帧与对应输入相同缩放比较，共各212帧，PSNR最小原片43.62dB/Real43.54dB/VOSR44.03dB，辅助验证无错帧及编码保真；不是模型之间的画质排名。
- 实际查看2秒预览，及最终0/2/4/6/8.5秒拼版抽帧，三栏动作/场景切换对齐，中文标签可读，细节裁切位置一致；preview仅用于排版，最终成品均完整时长。
- assemble.py、verify.py、输入SHA核验、过滤图、render-plan.json、verification.json及final-contact-sheet.jpg保存在同一comparison目录。未修改原片或两份独立超分结果，未发起服务器GPU任务。
- 总览已请求Codex打开，工具返回queued，不声称用户已经播放。媒体不提交Git；本次仅提交既有任务文档的拼版交付记录。
