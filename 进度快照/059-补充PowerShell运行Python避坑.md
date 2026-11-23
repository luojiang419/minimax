# 059 - 补充PowerShell运行Python避坑

生成时间：2026-08-07 09:03:41

## 已完成内容

记录 PowerShell 不能使用 Bash 风格 python here-doc 的问题，并给出 @ here-string 管道到 python - 的正确写法。

## 当前模块

避坑指南：032-PowerShell运行Python片段不要用BashHereDoc.md

## 当前 Git 状态

```text
fatal: not a git repository (or any of the parent directories): .git
```

## 代码前后对比 / Diff

```diff
--- 新增文件
+++ 避坑指南/032-PowerShell运行Python片段不要用BashHereDoc.md
+记录 PowerShell 中不要使用 Bash 风格 python <<'PY' here-doc。
+正确写法为：
+@'
+print("test")
+'@ | python -
```

## 验证结果

已新增避坑指南文档；前一轮功能验证仍有效。

## 待办清单

功能代码无新增待办；运行中的 7860 服务仍需重启以加载 058 中新增的后端参考图接口。

## 下一步

重启 Web 服务后进行真实页面最终验收。

## 避坑记录

本快照本身就是该 PowerShell/Python 片段运行问题的避坑记录。
