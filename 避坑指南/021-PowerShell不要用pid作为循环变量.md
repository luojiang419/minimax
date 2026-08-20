# 021-PowerShell不要用pid作为循环变量

生成时间：2026-08-06

## 问题
停止进程时写了类似：

```powershell
foreach ($pid in $pids) {
    Stop-Process -Id $pid -Force
}
```

会报错：

```text
Cannot overwrite variable PID because it is read-only or constant.
```

## 原因
`$PID` 是 PowerShell 内置只读变量，表示当前 PowerShell 进程 ID。变量名大小写不敏感，所以 `$pid` 也不能被覆盖。

## 正确做法
换用其他变量名：

```powershell
foreach ($processId in $targetPids) {
    Stop-Process -Id $processId -Force
}
```

## 后续规避
写 PowerShell 脚本时避免使用 `$pid`、`$host`、`$profile` 等内置变量名作为普通变量。

