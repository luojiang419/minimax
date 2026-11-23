# 047 - sqlite 上下文不会自动关闭文件句柄

## 现象

- SQLite 单元测试的读写断言正常，但 Windows 在清理临时目录时返回 `WinError 32`。
- 被占用的文件是测试创建的 `jobs.sqlite3`。

## 根因

`with sqlite3.connect(...) as connection` 只负责事务提交或回滚，退出 `with` 时不会关闭数据库连接。Windows 对仍有打开句柄的 SQLite 文件不允许删除。

## 本项目解决方式

- 在 `JobStore` 中使用自定义上下文管理器。
- 正常结束时提交事务，异常时回滚，并在 `finally` 中始终调用 `connection.close()`。
- 所有数据库读写统一通过该上下文管理器执行，避免遗漏关闭。

## 验证

运行 `python -m unittest tests.test_job_store -v`，测试结束后临时目录可正常删除，不再出现 `WinError 32`。
