# 043 - Path.iterdir 惰性异常与 PowerShell 末命令退出码

## 问题一：`Path.iterdir()` 的异常没有被预期捕获

### 现象

代码在 `try` 中创建 `output_dir.iterdir()`，但目录不存在时，`FileNotFoundError` 仍在后续 `for` 循环中抛出。

### 原因

`Path.iterdir()` 返回惰性迭代器。实际目录访问发生在迭代时，而不是创建迭代器时。

### 处理

需要在 `try` 内完成枚举，例如：

```python
try:
    candidates = list(output_dir.iterdir())
except OSError:
    return 0
```

后续涉及目录不存在、权限变化等容错时，不要只捕获迭代器创建语句。

## 问题二：PowerShell 多语句命令可能掩盖前序失败

### 现象

同一条 PowerShell 脚本中，前面的 Python 命令因相对路径错误执行失败，后面的 `npm run build` 成功，最终进程退出码仍为 0。

### 原因

PowerShell 默认以最后执行的外部命令退出码作为脚本结果，前序外部命令失败不会自动终止后续命令。

### 处理

- 关键验证命令分开执行；或在每条外部命令后检查 `$LASTEXITCODE` 并主动退出。
- 跨工作目录调用工具时使用绝对路径。
- 不要仅依据组合脚本的最终退出码判断所有步骤均成功，应同时检查每一步输出。
