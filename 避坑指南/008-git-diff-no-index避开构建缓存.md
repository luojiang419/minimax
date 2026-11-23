# 008-git-diff-no-index避开构建缓存

## 问题

在非 git 仓库里用 `git diff --no-index` 对比备份目录和当前 `control-panel` 目录时，如果当前目录已经构建过，会把以下可再生成目录也扫进去：

```text
control-panel/node_modules
control-panel/src-tauri/target
control-panel/src-tauri/gen
```

结果会产生大量无意义输出，甚至导致命令超时。

## 解决方案

给 `control-panel` 增加 `.gitignore`：

```gitignore
node_modules/
src-tauri/target/
src-tauri/gen/
```

后续做源码对比时优先只对比明确文件，或用排除规则避开缓存目录。

## 后续避坑

- 不要直接对整个已构建 Tauri 工程做无过滤目录 diff。
- 备份源码时只复制源码、配置、锁文件和必要资产。
- `node_modules`、`src-tauri/target`、`src-tauri/gen` 属于可再生成内容，不进入源码备份。
