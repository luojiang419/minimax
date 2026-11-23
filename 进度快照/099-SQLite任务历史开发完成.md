# 099 - SQLite 任务历史开发完成

生成时间：2026-08-17

## 已完成内容

- 新增 `outputs/jobs.sqlite3` 任务数据库配置与完整 SQLite 存储层。
- 新任务创建、运行、完成、失败、取消全生命周期持久化。
- 服务重启后仍可通过 `GET /api/jobs/{job_id}` 查询历史任务。
- 新增 `GET /api/job-history` 历史分页与状态筛选。
- 新增 `GET /api/jobs/{job_id}/download` 按任务 ID 补下载。
- 自动迁移最近 200 条原任务 ID，并为其余旧视频生成稳定历史 ID。
- 完成路径穿越防护、文件丢失 410、未完成 409 等错误语义。
- 公网 API 文档递增到 v1.2，README 补充任务数据库说明。
- 创建源码备份 `backup/v044-sqlite-job-history`。
- 本轮隔离测试数据库和 `app/tests` Python 缓存已清理。

## 当前模块与修改文件

- `app/config.py`
- `app/job_store.py`
- `app/jobs.py`
- `app/server.py`
- `tests/test_job_store.py`
- `tests/test_job_persistence.py`
- `tests/test_job_history_api.py`
- `API文档-云端调用.md`
- `README.md`
- `避坑指南/047-sqlite上下文不会自动关闭文件句柄.md`
- `避坑指南/048-PowerShell内嵌Python的SQL星号需整体引用.md`

## 代码前后对比

### 修改前

```python
self._jobs: dict[str, Job] = {}

@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = jobs.get(job_id)
```

- 任务只存在内存。
- 服务重启后 ID 失效。
- 用户必须保存输出文件 URL，且不能查询完整历史。

### 修改后

```python
self._store = store or JobStore()
self._migrate_legacy_history()
self._store.fail_incomplete()

@app.get("/api/job-history")
def job_history(...): ...

@app.get("/api/jobs/{job_id}/download")
def download_job_output(job_id: str) -> FileResponse: ...
```

- SQLite 成为任务历史主库。
- 单任务查询可回退数据库。
- 可分页查询并只凭任务 ID 下载。

## 验证结果

- `python -m unittest discover -s tests -v`：48 项通过，0 失败。
- `node --check web/app.js`：通过。
- OpenAPI 路由检查：3 个关键任务路由全部存在。
- SQLite `PRAGMA integrity_check`：`ok`。
- 当前真实视频目录隔离迁移：1573 条。
- ID 分布：原任务 ID 200 条，稳定 `file:` 历史 ID 1373 条。
- 清理检查：无 `job-history-*` 测试数据库残留，无 `app/tests __pycache__` 残留。

## 待办清单

- [ ] 等当前旧 Web 服务的内存队列完成后重启服务，加载新后端代码。
- [ ] 可选后续模块：增加 `Idempotency-Key`，从提交入口阻止网络重试造成的重复任务。

## 下一步

当前旧服务仍有 88 个活动任务，不能直接重启，否则这些仅存在旧进程内存中的排队任务会丢失。待队列完成后，通过控制面板或启动脚本重启 Web 服务；首次启动会自动创建并迁移 `outputs/jobs.sqlite3`。

## 已知问题与恢复说明

- 本轮没有重启正在运行的旧服务，因此公网接口暂时还不会出现新历史与下载端点。
- 新代码启动后，未来所有任务都会从创建时落库；异常重启前未完成的任务会保留 ID，并转成原因明确的 `error`。
- 当前仍没有幂等键；SQLite 解决的是“任务 ID 长期保存、查询、补下载”，不是重复 POST 自动去重。
