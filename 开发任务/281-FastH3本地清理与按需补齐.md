[CODEX_LONG_TASK_CONTINUE_V3]

# FastH3 本地清理与按需补齐

- 当前状态：全部完成。已删除 22,898,708,478 字节（约 21.33 GiB）的专用权重与已安装节点；普通/图片启动不补回节点，仅 VSA 任务按需补齐。
- 下一步：需要时选择 VSA 四步并提交纯文字任务，自动从魔塔校验补齐节点和专用模型。
- TODO：无本轮剩余项。没有重下大模型，没有停止现有多参考测试后端，没有发布应用或依赖。
- 最近验证：相关依赖回归 70 项通过；额外工作流/发布契约 83 项通过、8 项图片夹具初始化错误（修改前代码可复现）。清理前后其余 71 个模型文件的相对路径、大小、mtime_ns 完全一致。
- branch/commit：fix/fasth3-local-on-demand-20261107；起点 30da34b0，交付提交即本文件所在功能提交。2026-11-07 首次 Git 检查已将原分支提交推送；代理不可用后使用单次命令直连成功，本任务仅本地提交。
- 阻塞：无。另有 18280 端口的多参考测试正在使用共有运行时，不停止该进程，不修改共用权重和 Python 库。

## 目标与验收

仅移除 `minimax_h3_fastvideo_vsa_datafree_1300step_4step_int8_convrot.safetensors` 及 `custom_nodes/minimax_fasth3_vsa` 的本机安装。保留第三方可再现源码、完整已发布依赖清单及其哈希、FL2VA/Ref2VA 权重、文本编码器、VAE、Comfy Kitchen、核心兼容补丁，防止影响其他工作流。无需发布新依赖包或安装器。

普通启动、图片后端兼容准备不应重新安装 VSA 节点；仅 VSA 任务准备时从现有不可变魔塔依赖包恢复专用节点并校验，模型沿用已有固定 revision/SHA 下载。安装前继续执行队列与后端归属检查，不能结束其他任务。

验证覆盖：缺可选节点时普通启动无下载；其他节点损坏可修复且不附带安装 VSA；显式准备恢复 VSA 且缓存可复用；错误内容或忙碌后端不写入；标准/首尾帧/参考图/图片工作流契约回归。实际公开地址用小范围请求验证，不为验收重下 22.9 GB 权重。

## 实现与实际验证

- `app/h3_dependencies.py`：普通/图片准备只筛选本次必需节点；完整发布清单、归档 SHA 和逐文件校验保留，显式完整恢复仍可包含 VSA。
- `app/h3_vsa.py`、`app/comfy_client.py`：VSA 模型准备后恢复专用纯源码节点；校验下载、解包、队列空闲和后端归属后才安装，不改共有核心或 Python，取消时不继续安装。
- `scripts/h3-vsa-models.json`：复用已公开的 `20261025-turing-1/h3-nodes.zip`，仅复制 8 个 VSA 源码/许可文件；与本机 H3/Qwen 完整清单中的对应哈希完全相同。未创建、覆盖或上传依赖版本。
- 本机 `20261102-openjutsu-2` 完整节点包尚未公开（返回 404，来源见任务 273），不能拿它作为专用节点的恢复来源。本任务不修改该完整快照或无关启动依赖。
- 魔塔模型固定 revision 地址小范围请求返回 `206`，总长 22,898,594,920 字节。用户补充“验证可以下载就行”前，已完成一次隔离目录恢复：下载公开节点包 22,251,502 字节，验证归档 SHA `31b73515ada9bfb6eb7160bb413bb05c8860ed180c0844225be443159979c84f` 及 8 文件 SHA；只安装 VSA，第二次不下载。隔离目录自动清理，后续不再完整下载。
- 清理记录：`outputs/runtime/vsa-local-cleanup-20261107.json`。仅删除明确的专用模型与节点（113,558 字节）；专用验证标记和断点不存在。第三方可再现源码及共用依赖缓存保留。
- `python -m pytest -q tests/test_h3_dependencies.py tests/test_h3_vsa.py tests/test_qwen_dependencies.py tests/test_h3_models.py`：70 passed。
- `python -m pytest -q tests/test_canvas_workflow.py tests/test_image_reference_workflow_regression.py tests/test_openjutsu_workflow.py tests/test_h3_release_contract.py`：83 passed / 8 errors。8 错均在 `legacy_center` 初始化触发 `workflow_prompt_resources.profile` 的“提示词技巧与工作流架构不匹配”；将本次修改的三个 Python 模块在独立测试进程还原为 HEAD 原实现，代表用例仍报相同错误。不顺带修改现有图片提示词代码。
- 未执行新 GPU 生成，避免干扰正在运行的 18280 多参考基准；没有因本任务停止或重启服务。
