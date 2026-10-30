# [CODEX_LONG_TASK_CONTINUE_V3] 公网HTTP后台任务锁兼容修复

状态：已完成；当前反代地址已实际生成并播放成功，10项回归通过。
下一步：用户刷新反代页面载入新模块，旧页面建议Ctrl+F5；无需升级浏览器或重启服务。
TODO：无。
最近验证：真实非安全HTTP、原生Web Locks、窗口互斥、刷新恢复、租约接管防重复、图片连续排队、克隆上传共10项通过；同步检查和JS语法通过。5个公网关键JS地址内容SHA与当前web文件一致。公网首帧短样任务`71381816-81c7-4584-a7c4-9e69eebed811`最终done，经同一反代地址Range206读取、浏览器解码1056×608/2.333秒/readyState4，页面脚本错误0。
Branch/Commit：`fix/http-submission-locks`隔离工作树`.tmp/http-submission-fix`，基线`8164f1c`；主目录`feat/batch-task-demo`已有其他未提交改动，保留。
阻塞：无。自动回归全部隔离生成；用户追加要求反代地址同样正确生成后，另做一次经该公网页面提交的本机短样，不使用付费云端。没有重启服务。

## 目标与方案

- 用户地址 `http://115.231.35.105:7866/` 通过反代访问当前 `G:/app/minimax` 服务。修复现有HTTP使用，不修改反代或要求更新浏览器。
- HTTPS/localhost继续使用原生Web Locks；无该接口时在现有IndexedDB tasks store中保存所有者租约，无数据库升级，不丢失File/Blob快照。
- 续租、任务写入和提交边界在同一readwrite事务核验所有者；旧窗口被接管后不能提交。提交结果不确定的快照仍需人工确认，不自动重发。
- 补齐共享队列模块的HTTP UUID兼容，覆盖图片iframe独立上下文。
- 桌面唯一源码同步到视频、图片、克隆Web资源；当前服务静态文件直接生效，用户需刷新页面载入新模块。

## 实现与验证

- 原报错来自 `SubmissionQueue.open()` 强制要求 `navigator.locks`。公网HTTP禁用该接口，而localhost被浏览器视为安全上下文，所以本机正常、公网报错。
- 无Web Locks时，使用现有tasks store内保留的所有者记录；2分钟租期、20秒续租。所有者核验与任务保存/删除属于同一readwrite事务，保证过期窗口无法越过生成提交边界。已处于submitting但未确认的任务恢复为error，继续禁止自动重发。
- 页面离开时释放；由于pagehide中的异步IndexedDB删除可能被导航中断，增加仅含随机所有者标识的同步释放提示。提示只表示原所有者已退出，最终争锁仍由IndexedDB事务完成，正常刷新无需等待租期。存储失败时阻止提交，不降级成无锁运行。
- 同一共享模块补齐HTTP的UUID实现，解决图片iframe不能继承主页面兼容代码的问题。
- 反代实际链路排查还发现 `VideoEncoder/AudioEncoder` 同样在公网HTTP不可用。克隆准备流程在此环境上传原视频并保留start/end，交给已有服务端裁切；安全上下文仍用原浏览器裁切，上传选区后start归零。真实HTTP及localhost回归均覆盖1–3秒选区和参考图顺序。
- 更新旧HTTP克隆用例的当前UI文案“引用视频1”和后台快照上传编号断言；保持真实文件选择、素材换序、服务检查与云桥接链路。没有用伪造已上传状态跳过实际上传。
- 自动回归：`tests/test_submission_queue_http_browser.py`7项、原生取消/失败/快照恢复1项、克隆HTTP/localhost2项，共10项通过（14.05秒）。JS语法、`sync_browser_workbench.py --check`、目标diff检查通过。
- 用户反代页面在真实Edge非安全上下文运行：isSecureContext=false、navigator.locks不存在、UUID兼容可用。首页API地址显示反代来源，作品2465条；实际生成请求与成片播放均指向 `115.231.35.105:7866`。
- 实际点击生成：简洁编辑、首尾帧模式、首帧PNG由上一轮公开测试小船视频抽取；输入完整H3提示词以直接提交，未调用助手或付费API；时长2秒、4steps。浏览器只发出一次 `/api/generate-upload`，HTTP200，任务保存首帧为 `h3_refs/first_b5a65f78ae5a493689cddc47fa8259c8.png`。Chromium CDP未返回multipart请求体，不能用post_data_buffer判断有无文件；以服务端首帧记录和实际输入文件为准，没有因测试读取请求体失败而重复提交。
- 证据目录 `outputs/http254-validation/`；公网静态文件均为Cache-Control no-cache/must-revalidate，刷新即可获取新模块，不改正式版本、不发布安装包、不修改反代配置。
- 实际结果：`/outputs/本地H3-330-LWai-20261030-225116.mp4`。Comfy实际执行158.02秒，任务done且error为空；浏览器成片currentSrc仍为 `http://115.231.35.105:7866/outputs/...`，1056×608，2.333333秒，readyState4。请求Range返回206，文件头ftyp有效；输入首帧已保存，整条链路为同一个反代来源。
- `outputs/http254-validation/result.json`包含实际任务与播放证据，`completed.png`保存完成界面；两份public-smoke/result脚本可复查。首次生成提交后CDP读取multipart body得到空值导致验收脚本断言失败；通过服务端任务记录恢复监测同一任务，没有再次点击生成。最终公开浏览器页面脚本错误0。
- 主工作区原有修改保留；隔离分支仅提交本任务源码、同步副本、测试、5条资源哈希与文档，不混入既有助手/视频超分等改动，也不提交本机配置、媒体、Python或验证产物。当天GitHub检查已存在，本轮不推送、不发布。
- 浏览器返回页面缓存时刷新恢复持久化队列，避免复用pagehide已经释放的所有者。成片本地完整FFmpeg解码也通过，SHA256 `b3c8dada0219716b733175a8e0b5497bd5799009bed3d0c05e20d06788ae47dd`。
