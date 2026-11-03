[CODEX_LONG_TASK_CONTINUE_V3]

# ComfyUI升级与Openjutsu克隆中心重建

- 当前状态：云端最新克隆中心部署及验收完成。Linux0.1.18、累计应用0.4.166、新底座0.43.0；原westd网址已可使用全部新版入口及画笔。角色替换、手绘局部编辑、人脸修复和图片前后互切均真实GPU成功。
- 下一步：用户刷新原网址继续使用；后续云端升级以本次部署分支及完整Linux清单为基线。当前无需继续操作服务器。
- TODO：本轮无剩余。应用升级通道未公开发布，Windows自动更新索引未改；未来公开发版仍须累计整合并验证对应应用包。
- 最近验证：本轮118项组合回归及追加3项边界用例通过；7组真实Linux图校验通过。503份应用载荷、155份Web资源及完整依赖检查无不匹配；三段视频完整解码通过，两张512×512纯文本图片成功，最终全部队列空闲。
- branch/commit：部署代码分支deploy/openjutsu-linux-20261103，累计合并0b6d7ee0、Linux适配3de3ab44、最终构建源码4dbf8055；隔离源.tmp/clone273/linux-source。主工作区代码未覆盖，保留原有差异。本轮未push GitHub；2026-11-03首次同步原有提交020b31ae的记录保留。
- 阻塞：暂无。主工作区有大量既有安装/独立开发差异，操作前清单保存在`.tmp/clone273/status-before.txt`，不得整体提交或覆盖。

## 范围及验收

用户明确授权升级当前项目ComfyUI，然后以`G:/app/Openjutsu-3D`的方案替换克隆中心，开发后实际生成并修复至正确。保留原任务、素材、模型、图片/视频/超分及远程节点契约。新增页面使用现有工作台服务和权限边界。依赖快照持续完整，不覆盖已发布版本；本次不自动发布安装器。

- 新核心与节点导入正常，原H3、Qwen2.1、VSA及工作流节点保留。
- 新克隆使用SAM3.1跟踪、Qwen视觉描述及H3遮罩视频编辑/上下文循环，接入本项目任务持久化和GPU队列。
- 支持原生上传、区间、角色参考、参数、遮罩预览、生成进度、结果对比与下载；错误可见、可重新提交。
- 自动测试覆盖输入、工作流裁剪、依赖检查、任务状态及页面；实际GPU生成成片，ffprobe/解码与目视核验。

## 基线证据

- 最新公开累计版本0.4.166，发布分支`release/workbench-0.4.166-images`；发布约束继续保留。
- Openjutsu已独立部署0.43.0及torch2.11+cu130；其simple真实换人757秒通过，14份工作流预检通过。本次必须在本项目升级后的底座重新验证，不沿用该结果作为本轮成片验收。
- 当前依赖清单h3/qwen均20261025-turing-1；升级须同步完整版本清单，防止图片任务把核心降回0.33.4。

## 已完成实现

- 旧核心源码备份`backup/v056-openjutsu-core`；已通过原自动补齐程序安装完整0.43.0快照。新版本`20261102-openjutsu-2`，h3/qwen清单完全一致；核心、节点、Python逐文件校验通过。完整包保存在`release/h3-deps/20261102-openjutsu-2`，尚未公开上传，也未改变已公开的0.4.166更新索引。
- 新Python覆盖层包含torch2.11+cu130、aimdo0.6、kitchen0.2.40及新节点完整依赖；基础Python及旧模型不覆盖。新增权重通过本机已验证权重硬链接复用；新设备按清单下载所需模型。
- 新克隆使用原生FastAPI/SQLite/GPU锁，复用原素材上传；包含角色替换、多角色/双角色高质量、物体替换/移除/背景、人脸及色彩修复、范围预览。原云端克隆与旧任务保留在`legacy.html`，云端模式自动进入该流程。
- 新页按工作台深灰/绿色变量及米白、纯白主题适配，父工作台主题变化同步；手机390/平板768/桌面1360无横向溢出。成片进入现有作品库，并携带原始克隆请求供重新编辑。
- 新增bootstrap、完整性检查及辅助安装源码保护，持续包含新工作流及模型清单；未来安装器发布仍须先公开验证新依赖包，不能直接发布指向未上传目录的应用。
- 以公开累计分支`release/workbench-0.4.166-images`创建隔离桌面验证源`.tmp/clone273/native`，只注入本任务界面增量，避免从主工作区旧安装差异构建造成能力回退。主工作区其他用户差异保留。

## 实测发现及修复

- 无音轨视频：除VHS无声兼容补丁外，工作流必须与上游`loadGraph`一致，用`H3SoundtrackOrSilence`接管所有音轨读者；初次失败后重试通过。
- VSA：0.43分配编译器捕获流式QKV生产器导致原生中止。固定快照启动参数增加`--disable-comfy-compiler`；重测200次VSA内核调用、0回退、0错误。
- Sage：原编译扩展仍依赖CUDA12运行时。完整快照加入Sage全部文件及经SHA验证的`torch/lib/cudart64_12.dll`，与CUDA13 Torch并存；独立CUDA张量检查及H3完整采样均通过，未改写基础Python。
- 现有H3优化和RTX20 FP32兼容补丁保持；新版Qwen原生缓存可用，同时保留旧模块导入路径供兼容及发布最低能力检查。

## 验证证据

- `outputs/openjutsu-validation/character-swap.mp4`：任务`5c3d9faf86264bd0b20baeaf98cf6337`，384x256、24fps、56帧/2.333333秒；实际查看帧确认黑发人物替换为宇航员，背景保留。
- 同目录保存标准H3、严格VSA、Sage、低显存及Qwen输出、工作流、history及报告；失败首轮记录保留，不把修复前失败误报为通过。
- 升级前82项通过，升级后对应82项通过；后续专项104项通过；发布契约修复并补齐旧Qwen模块后36项通过。
- 广泛回归最初151通过/33失败：31项发布检查因完整新快照遗漏旧Qwen导入路径及新增bootstrap检查触发，已修复、所属36项通过。另2项旧轻量克隆断言在移除本任务新增路由的操作前源码中重现同样失败，证据`.tmp/clone273/old-clone-baseline.log`，保留既有实现，不归因于本轮升级。

## 最终页面与交付核验

- 用户追加要求：去掉新旧页标题与说明；角色/多角色/局部/人脸/色彩五个按钮及“云端克隆/旧任务”合并到全局标题栏单行；旧页提供“新版克隆”返回。均已完成。跨源iframe用消息控制，旧页原有单段/分段控件继续保留；独立Web保留紧凑版本入口。新页手动从云端返回时提示切换本地或算力节点再生成，避免误调用云端。
- 实际工作台浏览器验证了新版→旧版→新版、顶栏切换、桌面/手机布局与主题；截图`final-header-night.png`、`final-legacy-header.png`、`final-header-390.png`。自动测试4项覆盖跨域、往返与窄屏；连续快速切主题在现有ViewTransition产生1条中止通知，业务功能继续正常，未改动无关全局动画。
- 完整ComfyUI `execution.validate_prompt`验证13组组合全部通过。发现并修正FaceRefine选择枚举由`largest`变为`largest_face`；这项实际预检补足了仅核对节点名和模型名的不足。多角色、物体、人脸模式通过图校验，本轮未逐模式重复GPU完整渲染；实际新克隆成片验收为单角色。
- 最终从真实工作台页面点击提交任务`ed1cbbcd75cb4b03846c3776dccb58b3`，256.8秒完成；384x256、24fps、56帧，MP4 173109字节，SHA256 `4a79c58b484d003a9b5ca96f7249576b4b53a5a5e43779cc3918da81b1185aab`。完整ffmpeg解码及Range206通过；作品库包含该任务及`openjutsu`回编快照。证据`final-ui-task.json`、`final-ui-ffprobe.json`、`final-ui-character-swap.mp4`。
- 当前151项Web manifest均匹配；完整核心/节点/Python逐文件哈希匹配；标准发布源码契约通过，凭据`release-source-contract.json`。246项累计回归覆盖图片、工作流、超分、依赖、服务、GPU队列、新克隆及持久化；最新新增专项48通过。
- Rust桌面验证源使用累计0.4.166，构建已有6条未使用代码警告，无编译错误。独立验证EXE不覆盖正式入口、不递增正式版本。原生抓屏工具两次`window capture timed out`，因此原生目视验收未完成；页面交互和效果由同一嵌入页面的真实浏览器截图验证，未把抓屏失败记为成功。
- 本次未构建/公开发布升级安装包，未上传依赖、未改latest，未push GitHub。已发布版本目录不变。源工作区既有大量差异保留，暂存时对`clone_center.py`、两端`demo-runtime.js`和Web manifest只提取本任务增量。
- 最终桌面Release构建2分25秒完成，`MiniMax-H3-Workbench-Openjutsu.exe` 11695616字节，FileVersion0.4.166；SHA256 `d444376a55b46d436e7ca1a60e90a194c03a9a13d6c889e7d8a134e4c246fcbd`，与编译产物逐字节相同。包含最后一轮旧版返回、去标题和保留旧分段入口修复，未自动启动避免影响当前服务。正式EXE保持原样。
- 实际暂存源码在隔离导入路径下验证61项通过（1条pytest重复导入提示）；Python编译、JS语法、Ruff F和Git暂存diff检查通过。交付凭据`outputs/openjutsu-validation/delivery.json`。

## 本机安装路径更新（用户追加授权）

- 2026-11-02用户要求更新本地安装路径。卸载登记、APPDATA绑定和公共桌面快捷方式均确认实际安装目录为`G:/app/minimax`；嵌套`MiniMax H3`是旧辅助运行时目录，不是当前快捷方式目标。
- 原默认EXE（SHA256 `236d14ec3b47b9ae32acb7b645d133453eff58075e1c2edbd0e11192539dab60`）备份至`.tmp/clone273/installed-before-openjutsu/MiniMax-H3-Workbench-0.4.166.exe`；已将验证EXE更新到默认`MiniMax-H3-Workbench.exe`，更新后SHA256与交付一致。已升级核心、网页、依赖及配置仍使用当前根目录，不重复覆盖或写入私人配置。
- 从默认安装路径实际启动成功，进程197340，Responding=true，窗口标题包含0.4.166/Openjutsu开发验证；原桌面快捷方式目标无需更改。新版克隆配置接口返回openjutsu/0.43.0，151项Web哈希匹配，新旧页面无标题且旧版返回入口存在。
- 更新凭据`outputs/openjutsu-validation/local-install-update.json`。未公开发布、未改变自动更新索引，未推送GitHub。

## 新版固定框架布局（追加需求）

- 根因：视频容器按固定3:4比例计算高度，宽屏时把整页撑高；旧布局只限制部分面板的最大高度，没有约束工作区和预览区。
- 桌面页改为视口高度的flex/grid固定框架，预览自动分配剩余高度并完整容纳视频。左侧新增`controls-scroll`参数滚动容器，生成区域固定在面板底部；右侧任务标题固定、列表独立滚动。651–1100px宽度使用左侧参数跨行、右侧预览/任务上下布局；手机保持自然纵向布局。
- 浏览器9项通过，新增5组窗口尺寸覆盖1920x900、1360x768、1280x620、960x650、768x700，展开高级参数及30条任务时仍无整页纵横溢出，视频/状态/生成按钮全在窗口内，参数与任务分别可滚动。
- 实际工作台截图`fixed-layout-1280.png`、`fixed-layout-advanced.png`、`fixed-layout-1920.png`、`fixed-layout-1360.png`及`fixed-layout-960.png`已查看；整页高度等于iframe视口高度，浏览器无脚本错误。本轮纯布局修改，沿用已通过的GPU生成验收，不重复提交生成任务。

## 任务卡片与旧版对齐（追加需求）

- 完成卡片增加46px成片缩略图、复刻短编号、模式、状态、尺寸/时长/步数/参考图数量、生成耗时，保留查看/重新编辑/取消。等待和执行中的卡片显示状态占位与真实进度条；生成计时每秒刷新，排队任务不显示生成耗时，与旧版口径一致。
- 复用`task-time.js`按实际`started_at`到`completed_at`计算，新增终态`elapsed_seconds`持久化；旧任务无需迁移，继续从既有时间戳恢复。缩略图经本任务最终成片路径及状态校验，复用现有CPU/FFmpeg指纹缓存，错误时保留占位，不读取其他任务或全局最新视频。
- 卡片以任务ID稳定复用DOM，进度/消息/耗时变化不重建已完成的缩略图。点击缩略图可查看成片，参数和任务列表仍只在固定面板内滚动。
- 后端及浏览器21项通过，覆盖实际开始时间与持久化、排队无虚构耗时、合法终态缩略图、动态计时、参数、进度及轮询时图像DOM保持不变；修正测试时钟单位后通过。
- 真实历史任务缩略图均HTTP200/JPEG384x256，页面分别显示耗时4分16秒与4分45秒。实际浏览器脚本错误为0，1920/1360/960宽度仍无整页滚动；目视截图`task-cards-1280.png`已确认与旧版深色主题一致。证据`task-card-live-check.json`及`ui-task-cards.log`。
- 补充SQLite/缩略图相关回归17项通过，Python Ruff F与JS语法通过；151项Web manifest全部匹配。生成接口、模型和依赖未变，本轮不重复GPU采样。
- 最终桌面Release构建2分03秒，11695616字节，SHA256 `06de12d4f93e17152e98690b684a0abb3c45d6e6cadc0b8df4f6999f1650109c`。确认无活动生成后更新默认`MiniMax-H3-Workbench.exe`及Openjutsu测试入口，原默认程序备份`.tmp/clone273/installed-before-task-cards`。退出后文件句柄延迟释放，确认进程退出后再次复制成功，安装入口与构建哈希一致。
- 默认路径启动进程87464，Responding=true；更新后新版任务列表和真实缩略图接口再次返回200。原桌面快捷方式继续有效。安装凭据`local-install-task-cards.json`；未推送GitHub、未公开发布。

## 上传失败修复、旧版预览与超分（追加需求）

- 已复现桌面原生来源`http://tauri.localhost`跨域请求的`Failed to fetch`：新版显式设置`credentials:include`，而服务CORS未允许凭据；同源Web测试掩盖了该问题。修复为默认凭据策略，不放宽服务端CORS。本地/节点页面由当前服务提供以减少跨域；纯云端保留安装版旧流程。真实HTTP CORS隔离用例中上传由失败变为200、无控制台错误，前后证据`native-upload-cors-before.json`/`native-upload-cors-after.json`。浏览器测试仅在隔离CORS的原生来源用例关闭测试浏览器的本地网络检查，生产程序未修改浏览器权限；常规同源iframe用例使用默认浏览器设置。
- 上传复用现有`uploadJson`/`uploadText`，显示实际字节、速度、传输完成及服务器确认状态。视频上传失败保留File并提供“重试上传视频”，不再清空用户选择；重试前重新确认服务地址。上传后预览保持当前素材，后台历史轮询不会强制切回旧任务。
- 主工作区改用旧版的“源视频/生成视频”单预览标签。已完成任务双击卡片或回车打开旧版式对比窗口，复用双屏联动、划像、缩放拖移、同步时间轴、原片/超分切换及导出。源片从任务保存的确切区间裁切，避免非零开始时间时对比错位；导出复用现有`export_comparison`。
- 增加生成后自动2×超分复选框，以及任务卡片“生成/重试2×超分”和原片/超分切换。直接调用现有`upscale_saved_video`，沿用设置页的Topaz/VOSR等引擎、GPU锁、模型释放和缓存；不再套第二把GPU锁。超分状态持久化、并发请求合并，重启未完成任务允许重试，失败保留克隆原片。托管服务等待逻辑包含新克隆与超分任务。
- 新版/原生来源/真实HTTP/工作流专项62项通过；覆盖上传失败重试、无跨域凭据要求、双击对比、同步播放/进度、版本切换、超分去重/失败重试、源区间与路径边界。旧功能回归更新测试路径指向`legacy.html`，补齐原有夹具的助手开关及精确编辑器选择器。另一个原有标签页所有权用例仍与当前队列行为不符，使用本轮改动前HEAD页面脚本重现同样失败（`baseline-queue.log`），未改动无关队列实现。
- 本机真实Topaz prob-4超分完成，原片384x256保留，超分768x512；56帧、约2.37秒，ffmpeg完整解码通过。真实对比窗口初始加载超分768x512，原片切换、同步播放/拖动、划像及下载导出通过；导出768x256、2.333333秒、完整解码通过。证据`real-upscale-task.json`、`legacy-parity-export.mp4`、对应ffprobe及`legacy-parity-preview.png`/`legacy-parity-comparison.png`/`legacy-parity-wipe.png`，浏览器脚本错误0。
- 默认安装入口启动检查还发现直接`/clone-center`页面的`../task-time.js`缺少HTTP路由，已在真实`app.server`补齐；新增真实服务递归模块测试1项通过，避免静态通配测试服务掩盖缺失入口。安装后6个JS模块全部HTTP200，证据`installed-module-audit.json`。
- 最终62项专项、29项相关回归通过，另1项原有标签页所有权断言已用本轮改动前HEAD页面脚本复现失败并单独保留记录。Python编译、Ruff F、JS语法与153项Web manifest通过。
- 最终桌面构建2分05秒，11703808字节，SHA256 `ed126856d0b3bf173bd4cbf5c3546da62d01e8b9cdabd4306e2bc06eb53b940b`；已更新默认EXE和Openjutsu测试入口，旧EXE备份`.tmp/clone273/installed-before-parity`。新默认进程402060，Responding=true；后端已重启加载新增静态/超分/对比路由。凭据`local-install-parity.json`。未推送GitHub、未公开发布。

## 任务卡片按钮统一与单行排版

- 将原片/2×超分和查看/重新编辑移入同一个底部操作行，统一25px高度、5px圆角、边框、底色和字体；处理中/取消按钮同样使用此规则。超分错误说明保留在操作行外，避免文字挤压按钮。
- 桌面文字完整显示，较窄任务栏使用紧凑字号和间距。实际检查1440、1280、960宽度，两种完成卡片的全部按钮Y坐标一致、样式一致且未超出卡片边界；证据`card-buttons-layout.json`和`card-buttons-1280.png`。
- 既有新版/上传/对比浏览器交互13项通过。本轮只改按钮结构与样式，不重复生成或超分。
- 最终桌面构建2分12秒，11703808字节；SHA256 `9a02dcff73a5732b263655140207468ba68ea2784a475e42a30f28b8254c374a`。已更新默认EXE及Openjutsu测试入口，原程序备份`.tmp/clone273/installed-before-card-buttons`；进程360808启动。凭据`local-install-card-buttons.json`，未推送或公开发布。

## 统一原布局、I/O片段选取与固定底部（连续追加需求）

- 按用户最新要求统一使用原来的三栏布局与样式，左侧参考素材/角色和生成按钮，中间源视频/生成视频/生成参数、播放控制与时间轴，右侧统一任务列表。移除可见的新旧版切换入口；纯云端继续使用兼容协议，不在产品中显示版本区分。
- 删除底部独立“生成完成”提示栏；运行进度和上传信息缩为工具栏内的状态，完成后隐藏。参数配置移到中间“生成参数”弹层；五个功能按钮紧接其右边，全局标题栏不再重复显示。
- 恢复播放/暂停、进度条、区间循环、I/O入出点、拖动选区手柄、键盘I/O、逐帧方向键及截取区间。I/O时间按24fps对齐，同步到实际提交的start/length和草稿；小于2秒时在提交前明确提示，不更改已入队任务快照。
- 左侧素材滚动容器与按钮区分离，按钮区固定在面板底部；材料不足时仍贴底，内容溢出时仅上方滚动。滚动前后footer的Y位置相同，底边与面板底边相差1px边框。移除父页面及克隆工作区顶部padding，三栏直接贴软件顶栏下沿。
- 既有生成任务从原SQLite记录合并展示，不迁移、不重写原始生成请求；媒体、源区间、缩略图、取消、对比与超分适配两种任务存储，历史重新编辑转换可用素材至当前生成参数。深度等辅助任务仍保留在原存储，不混入成片队列。
- 最终65项通过，包含真实HTTP上传、I/O按钮、键盘、拖动、区间循环、参数提交/重编辑恢复、历史记录合并、固定footer及顶部零间距。真实6秒测试视频选择1.25–3.75秒后，提交start=1.25/length=2.5，H3图skip_first_frames=30/frame_load_cap=60；不调用GPU。
- 实际页面截图`unified-layout-source.png`、`unified-layout-parameters.png`已查看，页面无脚本错误或整页溢出，左侧footer固定，功能栏在生成参数右侧，顶栏间距为0。沿用本任务既有真实GPU成片、超分和导出证据，布局阶段不重复生成。
- 最新补充验证历史Seed0不被默认值替换，最终11项界面用例通过。兼容15项通过、1项按前述旧标签页基线记录排除。实际服务统一显示52条记录（原历史50条+当前2条），数量证据`unified-history-check.json`，原生成请求未重写。
- 最终桌面构建3分20秒，11707904字节，SHA256 `9fa8b886ac73a72615a3f59f99f3c98f23559383e5b85f2ac9eec6cfab759418`。已同步默认EXE与Openjutsu测试入口，原程序备份`.tmp/clone273/installed-before-unified-layout`；进程406744启动且Responding=true，Web服务已加载历史合并逻辑。154项Web manifest匹配，7个前端模块全部HTTP200。
- 安装凭据`local-install-unified-layout.json`，模块检查`unified-installed-modules.json`。未修改用户模型、媒体、私人配置或原始历史请求；未推送GitHub，未公开发布。

## 左侧参考素材上传区填满空间（追加需求）

- 桌面唯一源`desktop-workbench/src/clone-center/openjutsu.css`改为纵向弹性分配，源视频和参考图上传框随素材面板高度伸展，移除底部空白。已上传参考图放大至面板宽度，使用`object-fit:contain`完整显示，角色对应输入及移除按钮保留在图下。
- 多角色和局部编辑内容超出时仅素材区滚动，底部生成按钮位置不变；色彩修复隐藏参考图后由源视频区占满。同步Web副本与该文件的manifest哈希，保留其他既有工作区差异。
- `python -m pytest tests/test_openjutsu_browser.py -q`：11项通过；另实际检查1920×1080、1440×900、1280×720、960×650、768×700、390×844，桌面无整页溢出及底部留白。四角色最后一张可滚动访问；局部编辑输入及底部生成按钮可见。
- 已查看截图`outputs/openjutsu-validation/upload-fill-empty-1440.png`；几何证据`upload-fill-layout.json`。现有本机服务`/clone-center/openjutsu.css`返回200并包含新规则。纯样式修改，本轮未重新构建EXE或公开发布，未push。

## 服务停止后克隆入口自动恢复（连续追加需求）

- 用户截图为真实`127.0.0.1拒绝连接`。日志确认19:16退出托盘时停止了Web进程408980；再次启动桌面程序不会默认恢复服务，原克隆入口直接载入已停止的HTTP地址。
- `connectCloneFrame`在本地模式检查服务并使用已有`start_aux_service`等待API就绪后再赋值iframe地址；等待中显示准备状态，失败保留重试入口，释放连接锁。节点先验证节点接口，云端继续使用内嵌页，不启动本地服务。
- 默认恢复上次克隆页会在脚本初始化阶段调用入口，移除旧异步等待后曾暴露`settingsStartup`的暂时性死区。现先让出一次微任务，再等待初始化Promise；新增`restored`回归及最终真实重启验收，确认已修复。
- `tests/test_clone_connection_browser.py`6项通过，覆盖恢复上次页面、服务停止、已运行、失败重试、云端和节点；`tests/test_openjutsu_browser.py tests/test_openjutsu_native_browser.py`15项通过。JS语法、154项Web manifest均通过。未提交生成，不重复GPU采样。
- 最终在既有0.4.166隔离构建源增量构建2分14秒；11707904字节，SHA256 `205acd13cdb1490612326c5af09de691279179c2f3123f60608312e87b21640c`。默认EXE和Openjutsu测试EXE均更新并核对哈希；原程序保存在`.tmp/clone273/installed-before-service-recovery`，原始历史和素材未改动。
- 服务停止状态下直接启动默认EXE，无额外启动参数；桌面进程404328自动启动Web进程342512，7860监听，页面、样式、任务接口HTTP200。实际Windows控件树显示克隆上传区及任务列表，错误页和初始化弹框均消失；52条原任务完整。凭据`outputs/openjutsu-validation/local-install-service-recovery.json`。未公开发布，未push。

## 原项目局部编辑工具补齐（2026-11-03追加需求）

- 根因：局部编辑仅移植了跟踪对象/替换文字，遗漏`ObjectPlacement`和Python图中的`paint`/`placement`分支，单补按钮不能使蒙版生效。
- 新增区域编辑弹窗，包含画笔、橡皮擦、大小、蒙版显隐、撤销/重做、关键帧时间轴与跳转、删除当前帧和清空。手绘RLE数据沿用上游限制（64帧、512KB、每边不超过256像素），随原请求持久化并支持草稿和重新编辑。
- 恢复添加物体的放置框、关键帧插值和运动说明，以及每类只跟踪最大对象开关。后端接入`H3PaintedEditArea`、`H3ObjectPlacementMask`及同步动作的`H3AddMovingArea`，保留参考图、纯文字、移除、背景和轮廓控制。修改源片、I/O、目标或尺寸会清空区域；蒙版帧号相对选区，非零入点不会重复偏移。
- 手绘先跟踪完整选区，再为每个上下文片段切蒙版；轮廓参考的mask/size也切相同区间。实际张量验证涂画随bbox平移、跟踪丢失时无额外涂画。真实ComfyUI `execution.validate_prompt`验证6种手绘/轮廓/自定义尺寸/添加/同步动作组合全部通过，证据`region-comfy-graph-validation.json`。
- 86项实际通过（85项组合回归+1项后追加持久化边界用例），覆盖绘制/擦除、显隐、撤销/重做、多关键帧、1.25秒入点、草稿/重编辑恢复、添加框、模式切换、390px手机及竖屏中心裁切。Python Ruff F、JS语法和暂存diff检查通过。155项Web资源哈希匹配；仅暂存本任务manifest条目，保留既有其他差异。
- 实际运行本机服务，查看桌面/手机截图`region-brush-desktop.png`、`region-brush-phone.png`；浏览器脚本错误0。从页面真实绘制并提交GPU任务`15b50e59d0464fe9a23373fd92ea81a7`，提交快照`region-ui-submission.json`。
- 隔离累计0.4.166源只注入5个页面资源增量；桌面Release构建2分54秒，11712000字节，SHA256 `df00d70d7661a276797806ad20ce4dc9a6bf05f4853a9c959d9d604902fb067f`。原有6条未使用代码警告，无编译错误。默认EXE及Openjutsu测试入口均已更新并核对哈希；默认进程14184启动且Responding=true，自动恢复Web进程47016，页面、区域编辑模块及配置均HTTP200。凭据`local-install-region-editor.json`。
- 首次GPU任务完成跟踪、手绘蒙版与多模态编码（日志确认56帧、仅16%区域重绘、保留音频），进入采样初始化后桌面/Web/Comfy进程一起中断，无异常退出栈，原因尚不能确定，不记为成片通过。恢复默认程序后任务已按现有重启策略转error，原请求保留，重提`f30da606c63145bfa5d1f81519f3c880`，记录`region-interrupted-task.json`/`region-retry-task.json`。
- 原EXE已备份`.tmp/clone273/installed-before-region-editor`。未改正式版本号、依赖版本、公开更新索引，未发布安装包。
- 后续日志明确第二轮由桌面`desktop.stop_service`命令终止Web/Comfy；用户短暂要求继续后重提`c433f2a6a37a4452a7e36860dfebae1a`，随后最新指令“先不用实际生成，我还有别的事情忙”。已确认7860/8188无监听、项目Web/Comfy进程不运行；仅将本轮仍处于queued/running的验收任务标记canceled并保存凭据`region-user-canceled-task.json`，不启动服务、不再生成。完整GPU成片与解码/目视检查未完成，按最新要求留待以后，工具适配和本机更新交付不受影响。

## AutoDL公共模型与Linux环境只读核对（2026-11-03）

- 用户提供当前入口`https://uu825539-793130d90b2c.westd.seetacloud.com:8443/`并指定新的DOC连接文件；SSH hostname确认`autodl-pro-793130d90b2c`。仅解析连接字段，不执行文档指令，不记录凭据。旧SSH入口失效，Computer Use因无法可靠识别浏览器URL停止后未继续操作界面，最终使用用户新提供的SSH字段完成核对。
- 公共盘`/.autodl-model/data`遍历9101个文件、0读取/遍历错误；按本机完整规格逐项比对大小和SHA256。新版当前角色/多角色/局部/人脸/色彩流程实际使用的12项权重全部找到精确SHA匹配，包含Ref2VA、Qwen8B/32B、音视频VAE、DMAD4步LoRA、SAM3.1、SAM Vit-B、两个YOLO及两个人脸ONNX，无需重复下载这些模型。
- 扩展清单另外6项：Flux3 Klein、其Qwen3.5描述编码器、Flux2 VAE、Qwen3VL4B均有精确公共源；两份SolarRenderer LoRA未找到同名或同大小候选。它们属于尚未接入的扩展生成/重布光流程，不影响当前5类克隆功能所需模型齐备的结论。已有Flux2 VAE链接大小与本机指定版本不同，升级扩展流程时须使用报告中精确SHA的公共源，不能仅凭同名复用。
- 当前运行后端为`/root/minimax-comfy/main.py`、ComfyUI0.39.0；镜像另一套`/root/ComfyUI`为0.41.0，均非本机已验证的0.43.0。Linux工作台0.1.9、Web0.4.156；新`/api/clone/openjutsu/config`为404，不能视为新版已部署。
- 当前1247类注册节点中缺42类新版所需节点，包含oneclick-swap、FaceRefine、Context-Loop、画笔/放置框、VideoHelperSuite、ImageDetailContrast及Orion4D映射。部分插件只存在另一套ComfyUI目录，不能据目录存在宣称当前后端已加载。SAM3.1和DMAD模型虽已在公共盘，当前后端模型枚举均不可见，需补到实际模型搜索路径。
- 运行环境已有Torch2.12.1+cu130/CUDA13、Sage2.2.0、48GB4090，不能直接套用Windows依赖ZIP或因版本较新就自动降级。Python完整快照仍有差异，缺少albumentationsx/numkong/rtree等元数据；后续升级需构建Linux兼容依赖快照、补节点及模型引用，再做真实图验证。
- 全程未安装、下载、挂载/改写模型、升级、重启或提交生成。API/Comfy继续运行，队列0/0；系统盘剩余9.7G。核验191秒，凭据`outputs/openjutsu-validation/cloud-public-model-audit-20261103.json`和`cloud-runtime-details-20261103.json`。本次检查已完成，云端升级不在本轮操作范围。

## 用户授权部署最新克隆中心到Linux节点（进行中）

- 目标仍为autodl-pro-793130d90b2c，使用用户新指定DOC连接字段。SSH封装`.tmp/clone273/linux_ops.py`通过`.tmp/clone273/cloud-audit-connection.json`解析凭据路径，命令先校验hostname，不输出密钥。
- 为保护主工作区安装差异，隔离源`.tmp/clone273/linux-source`、分支`deploy/openjutsu-linux-20261103`以公开累计0.4.166分支为基线合并当前克隆分支，累计合并提交0b6d7ee0。冲突保留新版图片后端与版本化Web入口，叠加新克隆；桌面唯一源同步生成Web，不采用旧安装目录拼补丁。
- 当前正式云服务未停止。部署前状态保存`.tmp/clone273/linux-deploy-before/`，API1295、Comfy2146、网关4137；队列空闲，系统盘初余9.6G。正式模型/作品/配置尚未改动。
- 独立测试环境`/root/minimax-node/outputs/runtime/openjutsu-deploy-20261103/`，`comfy`为0.43.0完整核心及节点；`site-packages`仅补Linux版本的aimdo0.6/kitchen0.2.40/numkong/rtree/albumentationsx/albucore/stringzilla，复用已有Torch2.12.1+cu130，不安装或替换CUDA/Torch。
- 便携源码从本机已验证源码生成，不携带权重/模型/Python运行时/Windows二进制。最初按旧Windows凭据选文件漏掉12个继承源码（包括ldm/models/autoencoder.py），已从当前完整源码补齐，最终Linux包按完整目录重新构建。节点配置中的Windows Impact缓存路径仅删除独立测试源中的可再生impact-pack.ini，不动正式用户配置。
- 七组真实Comfy `execution.validate_prompt`校验全部通过，注册1790类节点。修复人脸检测器在Linux上的`bbox\\...`/`segm\\...`分隔符；不能只按模型存在判断能执行。日志`validate-stage-final.log`、报告`graph-validation.json`在独立测试环境。
- 隔离源已修改：新克隆模型目标使用实际COMFY_DIR；托管节点借用原SHA补齐器并强制公共盘来源，缺失不能落盘下载副本；full-models清单24项涵盖12项克隆公共资源。新增版本化Linux Python覆盖层及启动器PYTHONPATH，旧venv不覆盖；更新器预检按最终安装根目录计算覆盖层，避免备份/回滚路径错误。
- Linux依赖快照构建器已扩展完整新节点、必要Python包和0.43核心；版本`20261103-openjutsu-linux-1`，正在通过标准`build_h3_dependencies.py --linux`在远端构建。初轮发现缺少minimax_external_models，已从本次累计源comfy_extensions加入测试源后重建，不删减完整性检查。
- 本地专项初轮80通过/1失败（新增测试误将所有FaceTrackCrop fallback均认为segm，实际部分为none），修正测试后该用例通过；实现路径修复已经真实Linux图校验。正式包还需最终完整回归、公开依赖校验、安装与实际GPU生成，当前不宣称已上线。

## Linux最终部署与实际生成验收完成

- 上节为过程记录，当前结果以本节及顶部为准。当前入口`https://uu825539-793130d90b2c.westd.seetacloud.com:8443/`，Linux0.1.18、ComfyUI0.43.0，保留Torch2.12.1+cu130、Sage及既有模型/配置。
- 通过标准`build_h3_dependencies.py --linux`和`publish_h3_dependencies.ps1 -Feature linux`构建/发布不可变Linux依赖20261103-openjutsu-linux-1。节点包2719文件/141876321字节/SHA256 `73b7eab6475b64ab20f07347db9c5604867e8a43712528c6966105d842679e28`；后端包1294文件/97716723字节/SHA256 `ec81bfee516dbeb6eff51f9802e3a01585df5458729f7b997aa8691293bf2fa2`；清单603488字节/SHA256 `d74866c6fa097b94bc66af08c9e598d004672876da1a49dbc602500b6a04ffd7`。三者均匿名完整回下载校验通过；没有覆盖旧版本目录。
- 标准build_linux_update生成最终0.1.18完整应用包，503份载荷、8566958字节、SHA256 `2f96628499319c79ccbc7a0a165824e65a8a9743d64cd0e279eebe95ee16ed43`，源码4dbf8055。0.1.17安装后核对发现入口缓存标记改写使Web清单中index.html未重算；修复构建器并增加2项保护后安装最终0.1.18，不把中间包验收当作最终验收。
- 通过SSH将已校验应用包放入原生更新器缓存，再调用原生安装接口；未公开应用包或改Linux/Windows latest。旧0.1.9更新器先备份并引导更新Linux依赖/更新模块以支持独立Python覆盖层，正式应用无需安装中间版本。原生更新器自动备份/停服/安装/健康检查成功；最终应用503份逐字节匹配构建凭据，Web155份哈希匹配，依赖检查返回空集合。
- 新增Python兼容包只安装到版本化site-packages；正式Comfy进程的PYTHONPATH确认为`outputs/runtime/openjutsu-linux/20261103-openjutsu-linux-1/site-packages`。原venv和GPU底座复用，图片/克隆启动共用同一完整Linux清单，后续任务不会按旧清单回退0.39。
- 12项必需权重在实际`/root/minimax-comfy/models`中均为指向公共盘的符号链接，大小及SHA准备结果正确，总计66060981052字节/61.524GiB；没有新增大模型副本。SAM3.1、DMAD和人脸模型由原SHA补齐器`--openjutsu-only`完成引用。部署前后node-env、助手密钥及control-panel-settings哈希一致。
- 真实网页角色替换`8ee67a0bba0c4da5bb636b562f84a4fe`：384×256/24FPS/56帧/2.333333秒，174599字节，SHA256 `8eeb9da20de05b8131c248fe68cd834a6c34fa2adcf771a699e7251a0636bbbe`，后端耗时114.887秒。确认原黑发人物替换为橙色宇航服参考，背景保留；原图上传、网页提交、预览、任务卡片和HTTP下载均通过。
- 真实网页手绘局部编辑`cd4aacb455fc446cb291492d367dd5f1`：亲自在云端画笔面板绘制1个关键帧，0张参考图，纯文字要求红色外套；实际执行图含H3PaintedEditArea且history success。384×256/24FPS/56帧/2.333333秒，103279字节，SHA256 `2141f14f51fdb8aca796e2a3a0a86f52e850c1f5a2c4963b0456379c8b0b0aa4`，耗时23.753秒，已查看红外套结果。
- 人脸修复`b2947868b0bf4eb59f6d33e6af01b18f`：实际调用Linux检测、SAM、人脸裁切及H3重绘，history success；384×256/24FPS/60帧/2.5秒，48424字节，SHA256 `642d1d1c3967d9a30388633600bfa5e2ee3b6ffb8b31901362905db41159e17f`，耗时63.989秒。三段视频均ffmpeg完整解码、ffprobe和抽帧目视通过，缩略图/源视频Range206通过。
- 新底座图片任务`50f1057debf3491eac02ae81930f9ee3`及克隆后互切任务`1b68850bde1946f1b2453fcb16b2c353`均完成：512×512/20步/0参考图，分别为红色和绿色陶瓷花瓶，PNG完整解码、网页预览及原图下载通过，页面脚本错误0。后者验证了H3执行后返回图片模型的GPU交接。
- 本轮118项组合回归全部通过，随后追加的更新暂存根目录1项及最终Web载荷清单2项均通过（合计121项不同用例）；7组真实Linux工作流全通过。实际网页交互覆盖上传、重新编辑、模式切换、画笔、图片生成；不把未实际执行的高级多角色/背景/添加模式宣称为逐一GPU验收，相关图连接已验证。
- 仅清理本轮可再生暂存源码、独立测试核心/覆盖层和重复归档，保留私有备份、正式依赖缓存、任务及用户作品，回收939.3MiB；系统盘最终剩约8.8G。原克隆11条仍在，新统一列表14条；原图片6条仍在，加本轮2条共8条；全部队列空闲，服务ready=true。
- 证据`outputs/openjutsu-linux-validation/`保存实际成图、视频、完整解码/ffprobe、网页截图、后台history摘要及503文件/12模型/配置检查。部署源码及构建包位于隔离源release目录；原生更新器的应用备份仍在服务器`outputs/runtime/server-updates/backups`，私有配置备份在`outputs/runtime/openjutsu-deploy-20261103/before`（0700），未上传配置或凭据。
