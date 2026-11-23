[CODEX_LONG_TASK_CONTINUE_V3]

# 工作台默认 SageAttention 并移除短剧助手

状态：已完成（工作台解耦，短剧项目已独立保留）

下一步：无；如需发布工作台安装包，按现有发布流程使用本提交构建。

TODO：
- [x] 将工作台及安装器生成的初始配置默认加速方式统一为 `sage_attention`。
- [x] 移除桌面工作台中的短剧入口、运行时管理、AI 配置同步和作品聚合代码。
- [x] 从工作台仓库移除短剧专用前端资源和安装器打包流程。
- [x] 将短剧源码与现有数据迁移到独立项目，保留本地部署 H3 API 和此前新增的 AI 配置能力，并验证可独立启动。
- [x] 更新相关测试与历史任务状态，确认活跃源码不再包含短剧助手引用。
- [x] 完成语法、静态测试、Rust 测试、浏览器验收和构建验证。
- [x] 检查 Git diff/status，提交并推送本任务文件。

最近验证：
- 工作台：`python -m unittest tests.test_desktop_workbench_static`，21 项通过。
- 工作台：`cargo test --manifest-path desktop-workbench/src-tauri/Cargo.toml`，28 项通过。
- 工作台：`node --check desktop-workbench/src/demo-runtime.js` 通过。
- 工作台：`python tests/test_workbench_browser.py` 通过，功能审计全部通过且无 JavaScript 错误。
- 工作台：`npm run build` 通过，生成 release 可执行文件；验收后已清理可再生 Rust 构建缓存，避免残留旧短剧资源。
- 独立短剧项目：后端 Node 测试、前端 Node 测试和前端生产构建均通过。
- 独立短剧项目：使用迁移后的 `runtime-data` 启动成功，`/health`、前端首页和 `/api/v1/ai-configs` 均实测可访问，原有 4 条 AI 配置可读取。

branch/commit：工作台 `feat/workbench-upgrade-installer`（基线 `6a66af2`）；独立项目 `G:\app\LocalMiniDrama` / `main`（基线 `1f796de`）。本任务提交见两个仓库最新提交。

阻塞：无。

## 验收标准

- 新安装或无设置文件时，工作台默认返回并保存 `acceleration_mode=sage_attention`，同时 `sage_attention_enabled=true`。
- 工作台界面、命令注册、Rust 后端、Web 入口、安装器与测试中不再包含短剧助手集成。
- 工作台仓库中的 `LocalMiniDrama`、`data/local-mini-drama` 及短剧专用前端资源被移除；对应源码和数据在独立项目中可恢复使用。
- 独立短剧项目仍可启动，并保留本地部署 H3 API 兼容能力及现有 AI 配置增强。
- 相关测试与构建通过，且不引入与本任务无关的变更。

## 实施结果

- 工作台只保留 MiniMax H3 生成、服务管理和通用 AI 提示词优化能力，不再发现、启动、同步或聚合短剧助手。
- 工作台安装器不再复制或安装 `LocalMiniDrama`，原短剧前端资源和集成任务文档已删除。
- 独立项目迁移到 `G:\app\LocalMiniDrama`，原工作台数据迁移到其忽略提交的 `runtime-data`，可用 `run_standalone.bat` 独立启动。
- 独立项目新增 `local_h3` 协议：无需 API Key，通过 `/api/generate` 提交、`/api/jobs/{id}` 轮询、`/api/jobs/{id}/download` 取回结果；支持关键帧与最多 9 张参考图。
- 此前未提交的 AI 配置、时影 Gemini、主题和交互增强保留在独立项目中。
