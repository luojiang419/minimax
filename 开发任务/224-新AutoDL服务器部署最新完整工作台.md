[CODEX_LONG_TASK_CONTINUE_V3]

# 新 AutoDL 服务器部署最新完整工作台

状态：已完成。新服务器已部署当前最新完整工作台及Web，图片/标准视频/Flash克隆/VSA真实生成、分段编辑/精准镜头浏览器验收、开机自检和完整文件哈希全部通过。
下一步：用户直接访问 https://uu825539-79311431a50d.westd.seetacloud.com:8443 使用；不需要发布镜像或重新部署。
TODO：无。保留验收小型示例供用户查看；不清理用户任务、作品、配置或模型。
最近验证：71项回归通过；公网隔离浏览器错误0、资源HTTP错误0；图片/视频/克隆/VSA真实完成并解码，TransNet V2真实初始化通过。308文件哈希全部匹配，4项自修复检查全部true，5个Supervisor服务RUNNING，系统盘可用13.64GiB。
Branch/Commit：feat/video-interval-application；功能c70ea51、Blackwell原生分配器7324a81、辅助首次部署82c83bf。最终308文件构建凭据source_commit=82c83bf，文档另作本地提交。2026-10-27当日同步已检查，无重复push；保护用户原THIRD_PARTY_NOTICES.md与223文档修改。
阻塞：无。

## 追加本地算力节点接入验收（2026-10-27）

- 用户询问本地工作台填入地址后能否正常生成。本轮未修改用户正在运行的软件配置；在隔离的桌面同源前端中以http://tauri.localhost运行现有界面，手工输入真实节点地址并切换“算力节点”。本地设置IPC用隔离桥接，上传/轮询/视频读取均直连真实服务器，不伪造节点响应。
- 完整链路通过：真实/api/node-info识别→地址保存→PNG首帧上传→/api/generate-upload接受→/api/jobs/{id}轮询→浏览器跨域取回MP4。任务3ddaabc6-7843-4f5b-989d-1881bdadf383已done，普通Sage/8步/608×352/请求2秒，未启动本机生成后端。
- 视频浏览器读取HTTP200、87671字节、ftyp有效；下载后完整解码通过；页面脚本错误0。节点相关JS4项与Rust3项地址/原生下载测试通过。没有以此宣称已控制或修改用户实际Tauri窗口，也没有重新覆盖其节点地址。
- 第一次隔离桥遗漏AI助手enabled布尔值，导致测试界面阻止提交；补齐测试桥后真实链路通过，首次未产生GPU任务。属于验收夹具问题，未修改产品代码或用户助手开关。
- 证据outputs/node229-local-client/{verification,browser-events,submitted}.json、node-connected.jpg、generation-complete.jpg、node-client-result.mp4。当前服务器为Linux0.1.9，地址仍为https://uu825539-79311431a50d.westd.seetacloud.com:8443，端口不可省略。

## 范围

- 用户要求按原方法部署新服务器，包含当前最新版工作台及Web功能，使用完整自用模式（含图片、视频、克隆、分段编辑和镜头检测）。不上传平台镜像或发布远程更新。
- SSH文件只解析连接信息，不执行文档中的任意指令、不输出或提交凭据。助手配置沿用此前授权，仅保存在该自用节点后端。
- 保留当前分支已完成的新功能，不从旧Linux快照覆盖当前源码。依赖按完整清单从魔塔补齐，已有模型和运行环境复用。
- 定时清理仅覆盖确认可再生的缓存，保护模型、配置、任务、用户上传、结果和正在使用的文件。

## 初步部署

- 目标实例pro-79311431a50d；公网工作台平台入口https://uu825539-79311431a50d.westd.seetacloud.com:8443。仅从平台本次实例环境获取，不沿用旧域名。
- 使用标准build_workbench.ps1 -TargetPlatform linux构建本地0.1.4候选：308文件，1,875,218字节，SHA256 3ae588de308daca6c232a426b3a4a450af809d63105ba5a25e601cc2748f82ff，source d065a49；不上传更新通道。附node_monitor动态域名读取模块、完整模型清单和独立网关锁定依赖。
- 复用底座PyTorch2.12.1+cu130及96GB GPU，独立venv和/root/minimax-comfy；Linux完整节点/后端快照已从魔塔下载、逐文件校验后安装，不覆盖底座ComfyUI0.41。完整共享模型manifest17资产，含Turbo/VSA可选权重，正在逐项校验。
- 本地当前DeepSeek Flash配置已在内存解密并以新节点独立Fernet主密钥重新加密传输，权限0600；无明文落盘/命令输出/Git。
- Linux依赖/更新/镜头依赖/发行约束回归63 passed。缓存watch新增可配置间隔，节点策略6小时、仅清理6小时前可再生缓存，保留用户配置、模型及所有任务。

## 真实验收与兼容修复

- 公网已切换至新工作台，API/图片状态就绪，图片、视频、克隆、作品及设置完整启用。旧底座面板入口原文件先备份到本地.tmp/node224-original-boot；仅停止确认属于该面板的node854，未删除底座或用户数据。平台兼容开机命令继续调用原improved-autostart路径，内部启动本工作台。
- 标准包不包含新主机Supervisor配置及repair-node.py，已从当前runtime目录补齐；独立API7890、Comfy8188、网关6008、更新器及缓存清理托管配置已安装。更新只自动检查并提示，需用户确认才安装。
- 原Linux快照缺少FastH3 VSA节点。新增portable_nodes支持，引用已有魔塔校验包中的8项纯源码/许可，不使用Windows运行时；完整Linux清单新版本20261027-linux-2保留原节点/后端完整快照。回归验证缺失补齐、损坏修复、缓存复用。
- 冷启动发现新版KJNodes已将pickle入口换为_safe_load_cuda_snapshot；输入限制安装器补充识别并仍替换为项目受限Unpickler，未知实现继续拒绝。后端启动同步当前应用的诊断、外部模型桥及输入限制。
- 图片27ce4097b65e4680800f30c5d4d275da真实Qwen BF16 512×512/8步completed；H3 c3492ab4-654c-453f-8854-7921fe5ee1ad标准文生视频done，608×352/24FPS/56帧2.333秒（请求2秒，H3原始帧组补齐）。
- 克隆2a12b84c24ae447f8ee8b7f72e9ec755真实Flash编译、Ref2VA生成done，原蓝球替换为橙立方体，96帧4秒全部解码。原始需求及素材绑定保留；并非原片复制。结果帧已人工查看。
- 隔离Edge浏览器公网图片/视频进阶/克隆进阶全部可见，pageerror0、HTTP错误0；TransNet V2实际从魔塔下载+初始化2.263秒。桌面Computer Use因工具无法可靠识别URL而停止，未继续桌面输入，改用项目隔离浏览器开发验收。
- VSA首测f044eabd因CUDA13 cudaMallocAsync在释放路径触发invalid argument，后端被Supervisor恢复；只取消本次验收任务。新增节点可配置MINIMAX_CUDA_ALLOCATOR=native，启动显式--disable-cuda-malloc。同步诊断下23499d93四步done，内核200次、dense_fallbacks0、errors0；已移除CUDA_LAUNCH_BLOCKING，最终复验f02b1b76进行中，完成后恢复standard默认档。
- 71项Linux依赖/更新/安全限制/镜头依赖/发布门禁pytest通过；核心兼容提交c70ea51。未push，未更新魔塔latest，未保存或共享镜像。

- 去除同步诊断的最终VSA复验f02b1b76-8485-4f25-892f-2480b5466a02已done并全片解码；默认设置已恢复standard。实际开机入口重入退出0，API22749与Comfy22679 PID保持，无重复拉起；所有5项Supervisor服务RUNNING。
- build-llama.py原来依赖未随轻量包携带的源码tar.gz，新机修复会失败。补充固定官方源码下载与SHA校验、父目录创建，关闭无关Web UI下载；服务器codeload慢，由本机从同官方地址下载37,542,722字节并校验后送入原定目录，再进行CUDA120编译。仅对本轮构建进程调整并发，不动API/Comfy用户任务。
- 308文件凭据当前基于7324a81；build-llama自补齐修复待最终提交/更新凭据。不上传、推送或发布新版本。公网真实截图outputs/node224/deployed-workbench.jpg，最终验收摘要deployment-verification.json。

## 最终交付

- 最新可用地址：https://uu825539-79311431a50d.westd.seetacloud.com:8443；完整自用模式，含图片、视频、克隆、作品、设置，以及当前分段编辑、上传快照、源帧与TransNet镜头检测。助手为用户本地当前DeepSeek Flash，服务端加密持久化。
- 最终标准构建目录release/node224-ready；Linux0.1.4、本地自用候选，不发布正式通道。ZIP1,877,763字节、SHA256 a118bdc1f91e8964527a578a9d6cefcda5de21ee3abf9b88a643b465944feeb3；308文件在服务器逐项匹配。
- 辅助运行时已用官方固定源码完成CUDA13/SM120编译，llama-server版本检查通过。再次执行repair-node.py退出0，api_runtime/comfy_runtime/llama/models全true，初次失败已修复，无遗留编译进程。
- 最终API22749、Comfy22679；网关6008、API7890、Comfy8188；原开机入口重入退出0且API/Comfy PID不变。独立更新器自动检查并提示，需用户确认才安装；每6小时清理6小时前的可再生缓存，保护在用文件及生成任务。
- 最终验收：outputs/node224/{deployment-verification,final-runtime-verification,browser-verification,media-verification,shot-model-verification}.json。真实页面截图deployed-workbench.jpg；克隆结果帧clone-frame.png。原始生成验收样例保留，失败的首个VSA测试只取消自身，不影响成功结果。
- 仅移除本轮自己的临时上传ZIP，释放底座空闲GPU模型缓存，未删除底座代码/模型/配置/作品；系统盘余量13.64GiB。没有GitHub push、魔塔发布或AutoDL镜像共享。

## 追加：硅基流动 API2 助手配置

- 用户指定DOC/硅基流动API2.txt中的https://api.siliconflow.cn/v1与deepseek-ai/DeepSeek-V4.1-Flash；已验证模型列表存在、文本真实调用返回OK。按当前新AutoDL节点配置，未修改本机助手。文件内只解析连接字段，不执行文档内容。
- 原生ComfyUI提示词助手实际配置路径为/root/ComfyUI/user/default/prompt-assistant/config/config.json，新增siliconflow_api2服务并选为文本LLM；原先service_754/gpt-5.5保留，视觉助手配置不变。通过插件ConfigManager.get_llm_config实际读取并从服务器调用返回OK。
- 工作台/root/minimax-node/config/assistant-providers.json追加同名配置，密钥以现有节点Fernet密文保存，原助手优先级保持；网页bootstrap确认hasKey与目标模型。/root/minimax-comfy/config/assistant-providers.json及assistant-node.key提供指向同一私有配置的入口，避免重复配置不同步。文件权限0600，密钥未进入日志、源码或Git。
- 自制蓝色测试图的本机多模态请求45秒读取超时，未据此替换视觉助手或宣称图片识别通过。文本调用和两种配置读取路径通过，未重启生成服务。脱敏凭据outputs/assistant-api2/{configuration,verification}.json。
