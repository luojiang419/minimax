[CODEX_LONG_TASK_CONTINUE_V3]

# GitHub 完整源码与新设备开发迁移

状态：2026-12-04 已在 `sync/source-20261204` 保存主工作区源码与任务文档。
下一步：在新设备克隆接力分支，按任务文档及下表选择后续开发入口。
TODO：各功能的验证与发布待办沿用对应的任务文档。
最近验证：GitHub 上逐一核对 451 个本地分支的提交 SHA，并匿名下载接力入口、迁移文档、任务索引和 ARM64 源码，逐字节核对一致。功能回归、安装包构建与发布沿用各任务既有记录。
分支与提交：主工作区原分支 `fix/service-log-retention`，原提交 `99ba6cdc`。Windows 0.4.208 累计发布分支 `release/workbench-0.4.208-modelscope`，构建源码 `d459b4de`，发布记录 `808ed3e8`。
阻塞：45 个 G 盘历史工作树路径当前不可访问，已提交内容仍由 Git 分支和历史保留，目录内可能存在的未暂存修改无法核对。

## 2026-12-04 源码与任务文档迁移

- 主工作区保存 170 项现有源码及文档变更。接力分支汇总 `开发任务/` 中 410 份文件，补齐 `main`、上一接力分支和最新发布分支中缺少的任务文档。
- 独立功能保留各自的分支和任务历史。本机账号配置、密钥、模型、运行时、缓存、安装包和诊断压缩包留在本机。
- 当前工作树、已暂存内容和开发分支继续保留。源码仍按各任务原有状态验收。
- GitHub 本轮新建 37 个分支，正常快进 2 个。本地 451 个分支的提交 SHA 与远程逐一匹配，7 个仅在远程的分支保留。源码快照提交为 52c86971。
- 核对了 88 个可访问的工作树。9 个独立工作树复用内容相同的历史快照，1 个独立工作树新增接力快照。

| 原分支或提交 | 接力分支 | 提交 | 变更文件 | 状态 |
| --- | --- | --- | ---: | --- |
| `fix/assistant-failure-feedback` | `sync/assistant-camera-contract-20261101` | `3db33cbc` | 6 | 复用 |
| `feat/segment-editing-workbench-demo` | `sync/feat-segment-editing-workbench-demo-20261129` | `fb436dd5` | 19 | 复用 |
| `f15d3e01` | `sync/tmp-dlss5-native-source-f15d3e01-20261129` | `0a79b703` | 8 | 复用 |
| `build/local-assistant-queue-20261130` | `sync/build-local-assistant-queue-20261130-20261201` | `f0488647` | 7 | 复用 |
| `eb5cc1f8` | `sync/local356-eb5cc1f8-20261201` | `23f9cdfb` | 7 | 复用 |
| `fix/n004-public-settings-layout` | `sync/fix-n004-public-settings-layout-20261201` | `3cdb1965` | 9 | 复用 |
| `release/workbench-0.4.198-offline` | `sync/release-workbench-0.4.198-offline-20261129` | `3548594b` | 2 | 复用 |
| `release/workbench-0.4.185-dlss` | `sync/release-workbench-0.4.185-dlss-20261129` | `003924b9` | 61 | 复用 |
| `fix/stable-refresh-lan-video-205` | `sync/fix-stable-refresh-lan-video-205-20261204` | `4ff7115a` | 15 | 新增 |
| `deploy/youyun-workbench-20261201` | `sync/deploy-youyun-workbench-20261201-20261201` | `95d1af45` | 11 | 复用 |

## 2026-12-02 源码与任务文档迁移

```powershell
git clone --branch sync/source-20261202 https://github.com/luojiang419/minimax.git
cd minimax
```

- 快照沿用当前开发分支，包含工作台设置、离线工作流、深度视频工具和已暂存的 API 接口列表。API 目录源文件位于 `desktop-workbench/src/`，浏览器资源位于 `web/studio/`。
- `开发任务/` 汇总 380 份文件，快照保留 `进度快照/`、`功能开发文档/`、`避坑指南/`。补入 `main` 的池袋 Web 同步记录，沿用上一迁移快照中的最新迁移历史和 Ctrl 多选任务记录。其他分支的独立任务与代码版本按分支继续保留。
- GitHub 新建 6 个分支，9 个本地分支的提交 SHA 逐一与远程匹配。使用匿名请求下载并逐字节核对接力入口、迁移任务文档和 API 目录脚本。
- 本次涉及两个原有工作树。主工作区保留原暂存内容，`build/local-0.4.199` 的工作树检查为干净。默认 `main` 继续用于原有部署基线。
- `scripts/sync_browser_workbench.py --check` 在主工作区报告 HTML 与 manifest 不一致。HTML 的两处 Web 缓存版本参数来自基线。按 Git 对象校验时，已有 87 项 Web 资源哈希不匹配，快照新增 3 项均匹配。本轮保存现有源码，发布前按累计分支重新生成并验收 Web 资产。
- Codex 内置浏览器启动报系统找不到路径，交互回归改用 Edge。未执行 GPU 生成、完整功能回归、工作台构建或软件发布。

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
