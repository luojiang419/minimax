# 095 - SQLite 任务存储层

生成时间：2026-08-17

## 已完成内容

- 新增标准库 `sqlite3` 实现的 `JobStore`，数据库默认保存到 `outputs/jobs.sqlite3`。
- 支持任务新增/更新、按 ID 查询、历史分页、状态筛选和正逆序排列。
- 使用 `updated_at` 条件更新，避免并发状态落库时旧状态覆盖新状态。
- 支持批量导入旧完成作品，且不覆盖数据库中已有任务。
- 支持把服务重启前遗留的 `queued/running` 任务收口为可查询的 `error`。
- 启用 WAL、NORMAL synchronous 和 30 秒 busy timeout。
- 修复并记录 Windows 下 SQLite 连接未显式关闭导致文件句柄占用的问题。

## 当前模块与修改文件

- 配置：`app/config.py`
- SQLite 存储：`app/job_store.py`
- 专项测试：`tests/test_job_store.py`
- 避坑记录：`避坑指南/047-sqlite上下文不会自动关闭文件句柄.md`

## 代码前后对比

### 修改前

```python
WORK_LIBRARY_FILE = OUTPUT_DIR / "works.json"
```

项目只有最近 200 条完成作品的 JSON 索引，没有完整任务数据库。

### 修改后

```python
JOB_DATABASE_FILE = _path_env("MINIMAX_JOB_DATABASE_FILE", OUTPUT_DIR / "jobs.sqlite3")

class JobStore:
    def save(self, job: dict, source: str = "api") -> None: ...
    def get(self, job_id: str) -> dict | None: ...
    def list(self, offset=0, limit=100, status=None, order="desc") -> dict: ...
    def import_completed(self, items) -> int: ...
    def fail_incomplete(self) -> int: ...
```

## 验证结果

- `.venv\\Scripts\\python.exe -m unittest tests.test_job_store -v`：6 项通过。
- `app/job_store.py` AST 语法检查：通过。
- 临时 SQLite 数据库测试结束后可正常删除，无 Windows 文件句柄残留。

## 待办清单

- [ ] `JobManager` 创建、运行、完成、失败、取消状态接入 SQLite。
- [ ] 服务重启后从 SQLite 按任务 ID 查询。
- [ ] 历史任务分页 API 和按任务 ID 下载 API。
- [ ] 导入 `works.json` 与全量旧视频。
- [ ] API 文档、全量回归和大模块备份。

## 下一步

修改 `app/jobs.py`，将任务完整生命周期写入 `JobStore`，并增加重启恢复专项测试。

## 已知问题与恢复说明

- 当前仅完成存储层，`JobManager` 尚未调用它，因此运行服务行为还没有变化。
- SQLite 上下文不会自动关闭连接的坑已记录到 `避坑指南/047-sqlite上下文不会自动关闭文件句柄.md`。
