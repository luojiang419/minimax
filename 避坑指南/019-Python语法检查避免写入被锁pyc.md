# 019-Python语法检查避免写入被锁pyc

生成时间：2026-08-06

## 问题
运行：

```powershell
.\.venv\Scripts\python.exe -m py_compile app\server.py
```

可能遇到：

```text
[WinError 5] 拒绝访问。: 'app\__pycache__\server.cpython-312.pyc....' -> 'app\__pycache__\server.cpython-312.pyc'
```

## 原因
当前 Web 服务或其他 Python 进程可能正在占用 `__pycache__` 里的 pyc 文件。此时失败不一定代表源码语法错误，而是 pyc 写入/替换失败。

## 正确做法
做语法检查时使用不写 pyc 的方式：

```powershell
.\.venv\Scripts\python.exe -B -c "from pathlib import Path; [compile(Path(p).read_text(encoding='utf-8'), p, 'exec') for p in ['app/server.py','app/jobs.py','app/comfy_client.py']]; print('syntax ok')"
```

## 后续规避
- 开发验证优先用 `python -B` + `compile(...)`。
- 只有需要生成 pyc 或确认导入缓存问题时，再单独处理 `__pycache__`。

