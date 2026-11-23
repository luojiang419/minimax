# 084 - 云端 SageAttention 重启持久启用

生成时间：2026-08-09

## 已完成内容

- 定位云服务器重启后生成变慢的根因：Web 启动时只探测一次 ComfyUI `/object_info`；ComfyUI 尚未完成 KJNodes 加载时会把 SageAttention 固定为关闭，直到 Web 再次重启。
- 云端启动策略改为默认强制 `MINIMAX_SAGE_ATTENTION_ENABLED=true`，不再根据一次性节点探测静默回退慢路径。
- Supervisor 配置持久注入 `MINIMAX_SAGE_ATTENTION_ENABLED="true"`，服务器或服务重启后自动继承。
- 节点异常时保留现有健康检查，由 API 明确报节点缺失，不允许悄悄使用标准 Attention。
- 未修改任何 API 路由、请求字段、响应字段、地址或端口；现有调用方无需重新配置。
- 增加云端启动契约测试与默认 API prompt 加速接线测试。
- 云端重新部署并主动重启 Web 验证，重启后 `sage_attention_enabled=true`、`sage_attention_ready=true`。
- 使用原有 `POST /api/generate` 提交真实任务；ComfyUI prompt 包含 `PathchSageAttentionKJ`，`BasicGuider.model=["7",0]`，任务正常完成。

## 当前模块和修改文件

- 当前模块：云端 SageAttention 重启持久化与 API 加速保障。
- `scripts/start_web_cloud.sh`
- `deploy/minimax-h3-web.supervisor.conf`
- `tests/test_sage_attention.py`
- `tests/test_cloud_sage_startup.py`
- `backup/v041-cloud-sage-auto/变更说明.md`
- `避坑指南/042-云端启动竞态会让SageAttention重启后静默关闭.md`

## 代码前后对比 / Diff

修改前：

```bash
SAGE_ATTENTION_ENABLED=false
# 启动时只查询一次 object_info；查询过早即保持 false
export MINIMAX_SAGE_ATTENTION_ENABLED="${MINIMAX_SAGE_ATTENTION_ENABLED:-$SAGE_ATTENTION_ENABLED}"
```

修改后：

```bash
# 云端已部署 KJNodes，默认强制启用；节点异常由健康检查阻止生成
export MINIMAX_SAGE_ATTENTION_ENABLED="${MINIMAX_SAGE_ATTENTION_ENABLED:-true}"
```

Supervisor 修改前：

```ini
environment=PYTHONUNBUFFERED="1"
```

Supervisor 修改后：

```ini
environment=PYTHONUNBUFFERED="1",MINIMAX_SAGE_ATTENTION_ENABLED="true"
```

API 工作流修改前（重启竞态发生时）：

```text
UNETLoader -> BasicGuider
```

API 工作流修改后：

```text
UNETLoader -> PathchSageAttentionKJ(auto) -> BasicGuider
```

## 验证命令与结果

```text
python -m unittest discover -s tests -v
Ran 17 tests ... OK

bash -n scripts/start_web_cloud.sh
通过

公网 /api/status（部署后）
ready=true
sage_attention_enabled=true
sage_attention_ready=true

原 API 真实任务
POST /api/generate
job_id=f57beaff-825b-4e43-9b50-4d3aa54d5d41
PathchSageAttentionKJ: 已注入，mode=auto
BasicGuider.model: ["7", 0]
status=done
elapsed_seconds=85.2487

主动 supervisorctl restart minimax-h3-web 后
sage_attention_enabled=true
sage_attention_ready=true
```

API 兼容性检查：`POST /api/generate`、`POST /api/generate-upload`、`GET /api/jobs/{job_id}` 均保留，应用源码路由未修改。

## 备份与恢复

- 远端回滚：`/workspace/minimax-h3-web/.rollback/084-sage-auto-20260809-120834`。
- 远端回滚包含修改前启动脚本、Supervisor 配置、部署时任务与作品状态。
- 部署停止 Web 前任务已全部自然完成，保存到的活动任务数为 0，没有任务丢失或需要重排。
- 本地变更备份：`backup/v041-cloud-sage-auto/变更说明.md`。

## 待办清单

- [x] 修复服务器重启后的 SageAttention 启用竞态。
- [x] 持久化 Supervisor 环境变量。
- [x] 保持 API 契约完全不变。
- [x] 验证 API prompt 自动注入加速节点。
- [x] 完成真实生成与服务重启回归。
- [ ] 无必需待办。

## 下一步

继续使用原地址和原 API。后续服务器重启后可查看 `/api/status`，两个 Sage 字段应保持为 `true`；节点缺失时 API 会明确失败，不再静默走慢路径。

## 已知避坑和恢复说明

- 不要在 Web 启动时用一次性 `/object_info` 结果决定整个进程生命周期的加速开关。
- 环境变量由 Supervisor 持久注入，云端脚本也有默认 `true`，形成双重保障。
- 当前 API 接口没有任何变化；不要让调用方修改已有请求配置。
