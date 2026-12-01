[CODEX_LONG_TASK_CONTINUE_V3]

# GitHub 完整源码与新设备开发迁移

状态：2026-12-01 已推送当前源码、任务文档及 413 个本地分支，GitHub 分支提交逐一核对一致。
下一步：用 `git clone --branch sync/source-20261201 https://github.com/luojiang419/minimax.git` 恢复当前工作区快照，或按需要选择下表中的独立快照及累计发布分支。
TODO：各功能的开发与验收进度见对应任务文档。
最近验证：新增快照的 48 份 Python、37 份 JavaScript、12 份 JSON 验证通过，快照 diff 无空白错误。检查待推送历史中的 552 个新增 Git blob，42 处匹配均位于测试数据，未发现实际凭据或超过 50 MiB 的新增文件。
分支与提交：源码快照 `sync/source-20261201` / `9576b0ee`，主工作区保留 `feat/launcher-latest-deployment` / `af04e594`。默认分支 `main` 快进至 `394c3a61`。最新公开累计发布分支 `release/workbench-0.4.203-cluster-only` / `c71564e5`。
阻塞：20 个历史工作树目录已不存在，无法读取其可能残留的未提交文件。其已提交历史仍由本地分支覆盖并同步至 GitHub。

## 2026-12-01 全部源码与任务文档同步

- `git push --atomic --all origin` 一次成功，新建 31 个远程分支，正常快进 2 个。GitHub 共 415 个分支，本地 413 个分支的提交 SHA 全部匹配，保留 2 个仅远程存在的分支。
- 核对 94 个可读工作树，原工作树的 HEAD 和 Git 状态一致。5 个独立工作树的当前内容与既有快照相同，复用已推送的快照。两个旧工作树中相同的批量缺失文件仍保存在其历史提交中。
- 本轮为源码同步。安装包构建、软件发布和完整功能回归均未执行。

| 快照分支 | 源码提交 | 文件变化数 |
| --- | --- | --- |
| `sync/source-20261201` | `9576b0ee` | 85 |
| `sync/release-workbench-0.4.184-arm64-python-bootstrap-20261201` | `4779e32b` | 17 |
| `sync/fix-tray-start-stop-toggle-20261201` | `e3f6e0d7` | 1 |
| `sync/local356-eb5cc1f8-20261201` | `23f9cdfb` | 7 |
| `sync/release-workbench-0.4.173-workflow-picker-20261201` | `4b9661eb` | 58 |
| `sync/feat-linux-portable-deployment-20261201` | `ff52376d` | 2 |
| `sync/build-local-assistant-queue-20261130-20261201` | `f0488647` | 7 |
| `sync/deploy-youyun-workbench-20261201-20261201` | `95d1af45` | 11 |
| `sync/fix-n004-public-settings-layout-20261201` | `3cdb1965` | 9 |
| `sync/video-comparison-cache-build-60d7c7dc-20261201` | `13175847` | 6 |

## 2026-11-29 全部源码与文档同步

- 用户明确要求立即推送所有源代码和文档，范围包含主工作区及本地开发、发布分支；不合并不同阶段的功能实现。
- 当前主工作区原分支为 `feat/youyun-workbench-web`，基线 `756a185f`；最新开发快照使用 `sync/source-20261129`。
- 最新公开累计发布源码为 `release/workbench-0.4.199-upgrade-lifecycle`，发布记录提交 `7821c708`，构建源码 `b596dbe7`；发布证据以 `scripts/workbench-release-state.json` 和对应任务文档为准。
- 独立工作树未提交源码通过临时 index 和独立 `sync/*-20261129` 分支保存；保持原工作树、原分支及原 index。历史工作树的 G 盘 Git 指针使用当前仓库元数据读取，不修改其指针。
- 排除新增源码备份副本、下载的 ARM 安装器/压缩包副本、启动诊断和生成部署报告；保留规范 `tools/h3-arm-compat-1.0.0` 中的源码与说明。密钥、账号、模型、运行时、缓存和安装产物继续排除。
- 本次为源码保存，不构建或发布安装包；不将开发快照等同于已通过完整功能回归的发布源码。

- `git push --atomic --all origin` 成功：381个本地分支均已同步，其中183个新建远程分支、2个分支正常快进；远程共383个分支，保留远程原有分支，无强推、删除或冲突。无本地tag需要同步。
- 通过 `git ls-remote --heads origin` 将381个本地分支逐项与GitHub提交SHA核对，全部一致；主工作区已清洁。
- 主工作区159个文件的源码快照为 `34d9dfcc`，同步验证记录为 `c33760d5`；本记录随后单独提交并推送，最终提交见分支最新历史。

### 本轮独立工作树快照

| 快照分支 | 提交 | 实际变更文件 |
| --- | --- | --- |
| `sync/fix-assistant-failure-feedback-20261129` | `6696d5d8` | 6 |
| `sync/feat-segment-editing-workbench-demo-20261129` | `fb436dd5` | 19 |
| `sync/tmp-dlss5-native-source-f15d3e01-20261129` | `0a79b703` | 8 |
| `sync/tmp-local356-eb5cc1f8-20261129` | `3e1b6aac` | 8 |
| `sync/release-workbench-0.4.198-offline-20261129` | `3548594b` | 2 |
| `sync/release-workbench-0.4.185-dlss-20261129` | `003924b9` | 61 |

其余独立工作树在Git换行规范化后没有实际内容差异，不另建空快照。

## 2026-11-16 最新源码同步

- 用户本轮明确要求发布最新源代码到 GitHub，覆盖旧任务记录中的暂不推送要求。
- 开发快照保存当前工作区源码、测试、完整依赖清单、工作流资源及任务文档；不把开发快照等同于已验收安装包。
- 同时推送最新公开 0.4.175 对应累计发布分支，以便直接恢复经过发布验收的源码；构建源码 `8c3984aa`，完整发布证据见任务303及 `scripts/workbench-release-state.json`。
- 排除本机检测状态、账号配置、临时 EXE、新增备份副本、生成的部署报告；这些本地文件保留，不删除输入输出，不构建或发布安装包。
- 本轮不合并默认 `main`，不混合其他独立开发工作树。
- 本轮仅做源码保存和静态验证；原有功能验收结果以对应任务文档为准。312个文件纳入提交，52个新增备份文件及17份生成部署报告留在本机；模型、运行时、账号状态及所有输入输出均不动。
- `git push --atomic -u origin sync/source-20261116 release/workbench-0.4.175-reference-range` 成功，两条远程分支均已建立；未强推、未修改默认分支及其他独立工作树。
- 用户随后明确要求设为公开仓库，已执行 `gh repo edit luojiang419/minimax --visibility public --accept-visibility-change-consequences`。GitHub返回 `PUBLIC`，无认证请求仓库API及最新开发分支README均成功（HTTP 200），新设备可匿名克隆。

## 2026-11-01 历史同步记录

## 范围与原则

- 用户明确授权立即推送全部源代码及任务文档，以便新设备继续开发；覆盖旧文档中“暂不推送”的限制。
- 保存主工作区全部现有源码修改、新增测试、任务文档、避坑指南及脱敏的服务器部署归档。
- 独立工作树的未提交源码另存快照分支，保留其原分支、工作区及 index；不把不同阶段的实现自动混合。
- 推送本地开发与发布分支，保留最新 `fix/image-native-download` 的 0.4.161 发布源码。
- 不提交密钥、账号资料、本机任务状态、模型、Python/ComfyUI 运行时、缓存、安装副本或安装产物；本机原文件保留。
- 本次是源码迁移备份，不代表所有开发中分支通过完整功能回归，不构建或发布安装包。

## 独立工作树快照

以下快照使用独立临时 index 和新分支保存，逐项确认原工作树及原 index 的 Git 状态保持不变：

| 快照分支 | 提交 | 实际源码变更文件 |
| --- | --- | --- |
| `sync/assistant-camera-contract-20261101` | `3db33cb` | 6 |
| `sync/segment-editing-demo-20261101` | `b744000` | 19 |
| `sync/workflow-model-production-20261101` | `6deb7a9` | 62 |

另外一个旧工作树仅有两个安装锁文件，不包含未保存源码，无需另建快照。

## 验证边界

- 本次仅做源码保存、迁移文档与 GitHub 同步；未运行全套功能测试、未构建或发布软件，未自动合并不同开发阶段的分支。
- 原独立工作树的未提交状态保留，其新增源码已可从对应 `sync/*-20261101` 分支恢复。
- `main` 默认分支保持原有基线，新设备应使用迁移文档给出的显式分支克隆命令。
- 无本地 tag；全部本地分支和其可达提交已推送，没有强推或改写远程历史。
