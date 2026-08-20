# 048 - PowerShell 内嵌 Python 的 SQL 星号需整体引用

## 现象

在 PowerShell 中使用 `python -c` 执行 SQLite 统计时，SQL `SELECT COUNT(*)` 中的 `*` 被 PowerShell 当作独立命令，出现：

```text
The term '*' is not recognized as a name of a cmdlet
```

## 根因

命令同时混用了 PowerShell 双引号、Python 双引号和 SQL 双引号。外层字符串提前结束后，剩余的 `*` 落回 PowerShell 解析层。

## 本项目解决方式

- PowerShell 外层对整段 Python 代码使用单引号。
- Python 字符串和 SQL 使用双引号。
- SQL 内部必须出现单引号时，在 PowerShell 单引号字符串中写成两个单引号。

示例：

```powershell
python -c 'import sqlite3; c=sqlite3.connect("jobs.sqlite3"); print(c.execute("SELECT COUNT(*) FROM jobs WHERE id LIKE ''file:%''").fetchone()[0]); c.close()'
```

## 验证

隔离任务数据库执行结果：`PRAGMA integrity_check=ok`，总任务 1573，原任务 ID 200，合成历史 ID 1373。
