# 032-PowerShell运行Python片段不要用BashHereDoc

## 现象
在 PowerShell 中尝试使用 Bash 风格 here-doc：

```powershell
python - <<'PY'
print("test")
PY
```

会触发解析错误：

```text
Missing file specification after redirection operator.
```

## 原因
`<<'PY'` 是 Bash 的 here-doc 语法，PowerShell 不支持这种重定向写法。

## 正确做法
在 PowerShell 中用 here-string 管道给 Python 标准输入：

```powershell
@'
print("test")
'@ | python -
```

## 后续规避
- 在本项目里运行临时 Python 验证片段时，统一使用 `@'...'@ | python -`。
- 不要把 Bash here-doc 直接搬到 PowerShell 命令里。
