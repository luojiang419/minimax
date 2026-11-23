# 010-队列位置不要用uuid排序

记录时间：2026-08-05

## 问题现象

为生成任务增加排队位置显示时，最初使用 `created_at + id` 对 `queued` 任务排序。连续快速提交多个任务后，多个任务的 `created_at` 很接近，最终会被 uuid 字符串顺序扰乱。

实际表现可能是：

```text
job-1 queue_position=3
job-2 queue_position=1
job-3 queue_position=2
```

但真实执行顺序仍是提交顺序。这样会导致前端显示的“前方还有 N 个任务”不可信。

## 根因

`ThreadPoolExecutor(max_workers=1)` 的执行顺序来自提交顺序，不来自任务 id。uuid 只保证唯一，不保证递增，也不能作为排队顺序。

## 解决方案

在 `JobManager` 内部维护递增提交序号：

```python
self._job_order: dict[str, int] = {}
self._next_order = 0
```

创建任务时在同一把锁内记录顺序：

```python
with self._lock:
    self._job_order[job.id] = self._next_order
    self._next_order += 1
    self._jobs[job.id] = job
```

计算队列位置时按该序号排序：

```python
queued_jobs = sorted(
    (item for item in self._jobs.values() if item.status == "queued"),
    key=lambda item: self._job_order.get(item.id, 0),
)
```

## 后续规避

以后所有排队、重试、取消、持久化恢复相关逻辑，都不要用 uuid 或文件名推断顺序。需要明确的提交序号、入队时间戳加单调计数器，或持久化队列表顺序。
