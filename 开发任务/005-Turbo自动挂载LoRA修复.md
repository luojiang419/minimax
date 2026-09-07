# Turbo 自动挂载 LoRA 修复

状态：修复与真实生成验证完成；最新界面提示待重开控制面板
当前阶段：3/3
最后更新：2026-09-07

## 当前状态

用户明确要求修复“选择 Turbo 8 步后不会自动加载 LoRA”，不是只补做手动挂载测试。已定位两个可复现漏洞：控制面板 fs::write 截断配置文件，Python 读到空/损坏 JSON 会静默回退 Sage；ComfyClient 在追加 Turbo/Sage 必需节点之前已计算 missing，导致漏检。

现有 build_prompt 在明确收到 turbo_8step / turbo_8step_sage 时已经自动插入 LoRA，但运行层会从 prompt 反推模式，无法发现预期 Turbo 的图遗漏了 LoRA。旧任务数据库只存 steps、不存加速模式，不能断言所有历史 8 步任务都开启过 Turbo。

## 下一步

后端修复已在当前服务生效。正式入口 release/MiniMax-H3-Control.exe 已更新为最终 0.2.22 构建；退出当前面板并重新打开此入口，即可加载最终持续状态提示。不要重复提交本次 GPU 测试。

当前运行的 0.2.22 已包含原子保存和保存后生效检查，但晚一轮构建增加的持续提示尚未在该进程重新加载。自动审批拦截了组合恢复/替换/重启操作，未提供具体原因；已改为单独安全恢复 Sage 配置、更新未运行的稳定入口并核对哈希，未强制终止当前面板。

## TODO

- [x] 复现配置截断导致 Turbo → Sage 回退。
- [x] 复现缺少 LoRA/Sage 节点仍返回 ok=true。
- [x] 后端修复、持久化模式、提交校验与回归测试。
- [x] 控制面板原子保存和生效状态校验。
- [x] 整体测试、构建、后端部署及真实生成。
- [x] 更新稳定入口；当前面板重开提示见“下一步”。
- [x] Git 内容检查与文档整理；提交和推送见分支历史与最终汇报。

## 验收标准

- 选择两个 Turbo 模式都自动生成正确的 LoRA 主模型链路、Euler/Beta/8 steps。
- 空/损坏配置不得被当作 Sage 正常提交；新安装无配置仍使用默认值。
- LoRA/Sage 节点或模型缺失必须明确失败，不进入 GPU 采样。
- 预期 Turbo 的图若缺少、旁路或禁用 LoRA，在执行前被阻止。
- 队列执行沿用提交时模式，之后切换设置不会改变已提交任务；模式可从任务 API/数据库追溯，旧记录保留未知。
- 保存配置不会暴露半个 JSON；保存失败不显示虚假的新设置，环境覆盖导致不一致时明确提示。
- 真实生成至少验证 Turbo-only 自动加载及完整视频输出；先前组合模式三轮仅作为既有证据。

## 技术方案与文件清单

app/config.py、app/comfy_client.py、app/jobs.py、app/job_store.py、app/server.py、新加速图校验模块与相关 tests；控制面板 main.rs/main.js、版本文件；必要说明文档。

保留显式云端环境变量优先级；不把所有 steps=8 的标准/Sage 任务强制改成 Turbo。数据库仅增量添加模式列，不改写旧历史。

## 最近验证

修复前复现：完整配置读为 turbo_8step，截断后读为 sage_attention；仅提供基础节点时 turbo_8step_sage 检查返回 ok=true、sage_attention_ready=false。

分支：fix/turbo-auto-lora-loading。Python 全量 82 项通过，Node 界面状态 4 项通过，Rust 5 项通过（含 Windows 原子替换并发读取测试）；py_compile、node --check、git diff --check 通过。0.2.22 Release 构建成功。

真实生成：已部署后端，使用保存的 Turbo-only 配置提交 0.6MP/5 秒文生视频，请求 steps=12，API 自动记录 steps=8、acceleration_mode=turbo_8step；实际 queue/history 的 LoRA 链路核对通过，日志确认主模型 208 patches。ComfyUI prompt_id 为 1dff13aa-1307-4d2a-aa6a-7c60ef4e7f11，任务成功，运行 321.528 秒（5 分 22 秒）。ffprobe 确认 1056×608、124 帧，ffmpeg 完整解码通过，中间帧已查看。数据库 quick_check=ok，真实任务模式已持久化。

输出：outputs/web/1dff13aa-1307-4d2a-aa6a-7c60ef4e7f11.mp4。证据：outputs/turbo_fix_validation_20260907/。测试后恢复 sage_attention，无运行或排队任务。

桌面验证限制：新版进程已启动且辅助功能树可读取；输入动作返回 coordinate input geometry is unavailable，刷新截图又遇到 SetIsBorderRequired / 0x80004002，因此没有声称完成实际界面点击验证。真实测试通过原子更新共享配置选择模式，不手改 prompt，随后走正式 /api/generate；Rust 并发测试覆盖控制面板使用的实际保存函数。

测试脚本初次执行发现 sqlite3 测试连接在 context manager 退出后没有关闭，导致 Windows 无法清理临时数据库；改用 closing 显式关闭后全量通过。产品数据库连接已有 finally close，不受影响。

## 结论

已修复可复现的配置读取静默回退与节点漏检，并补充按提交模式强校验主模型链路。新版自动挂载已通过正式 API 的真实 GPU 生成验证；没有把普通 steps=8 强制转换为 Turbo。历史记录缺少模式元数据，不能据此宣称每次旧故障都由同一原因引起。

## 接力信息

[CODEX_LONG_TASK_CONTINUE_V3]

先阅读本任务状态、检查 Git 和实际队列。不要重复提交 GPU 测试；不要将先前手动指定模式的三轮成功当成本次修复验收。
