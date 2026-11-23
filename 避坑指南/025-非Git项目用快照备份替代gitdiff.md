# 025-非Git项目用快照备份替代gitdiff

## 问题
当前 `G:\data\app\minimax` 不是 Git 仓库，直接执行：

```powershell
git diff -- web\index.html web\styles.css web\app.js
```

会报：

```text
fatal: not a git repository (or any of the parent directories): .git
```

或进入 `git diff --no-index` 的用法提示。

## 处理方式
- 不依赖 Git diff 作为本项目默认变更依据。
- 大模块改动按项目约定保存到 `backup\v版本号-描述`。
- 在 `backup\...\变更说明.md` 和 `进度快照\序号-描述.md` 中记录关键代码前后对比。

## 后续避免
- 接力任务开始时先检查是否存在 `.git`。
- 若不是 Git 仓库，直接读取最新 `进度快照`，并用备份目录做溯源。
