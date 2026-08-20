# 云端启动竞态会让 SageAttention 重启后静默关闭

## 现象

服务器重启前 SageAttention 正常；重启后：

```text
PathchSageAttentionKJ 已安装并存在
sage_attention_ready=true
sage_attention_enabled=false
当前 API prompt 不包含节点 7
```

GPU 仍然 100% 运行，但生成比启用 SageAttention 时慢。

## 原因

Web 与 ComfyUI 同时自启动。旧云端脚本在 Web 启动时只请求一次 ComfyUI `/object_info`：

- 若 ComfyUI 已完成 KJNodes 加载，结果为 true。
- 若 ComfyUI 端口尚未就绪或 custom node 仍在加载，结果为 false。
- false 被导出成 Web 进程生命周期内固定的环境变量，即使节点随后就绪也不会自动更新。

这是启动时序竞态，不是 SageAttention 被卸载。

## 解决方式

- 云端脚本默认导出 `MINIMAX_SAGE_ATTENTION_ENABLED=true`。
- Supervisor 同时持久注入该变量，确保服务器重启后仍生效。
- 保留运行时节点健康检查：节点实际缺失时阻止生成并返回明确错误。
- 不允许因为短暂探测失败静默退回标准 Attention。

## API 兼容原则

加速属于内部工作流实现，不应改变公共 API。修复时不得调整接口地址、HTTP 方法、请求字段、响应字段或轮询语义，现有调用方无需重新配置。

## 验证方法

不能只看安装目录，应同时检查：

1. `/api/status` 的 `sage_attention_enabled` 与 `sage_attention_ready` 均为 true。
2. 实际 ComfyUI queue prompt 包含 `PathchSageAttentionKJ`。
3. `BasicGuider.inputs.model` 指向 `["7", 0]`。
4. ComfyUI 日志出现 `Using sage attention mode: auto`。
5. Web 服务重启后重复以上检查。
