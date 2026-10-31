# Prototype Instructions

## 用户已确认的界面偏好（2026-10-31）

- 所有设置子页面左上角都不显示面包屑、与左侧栏重复的页面标题和副标题，直接展示内容，避免占用垂直空间。
- 主操作按钮合并至现有内容工具栏：创建工作流放工作流库工具栏；引用本地模型放基础工作流行；下载设置放模型库目录行。
- 顶部的默认工作流下拉与操作工具栏需要固定显示，滚动内容时仍可操作；下载页顶部筛选和批量操作也遵循此规则。
- 下载目录提供“选择文件夹”，读取真实本机目录并回填完整路径；支持磁盘切换、返回上级、进入子目录和取消保留原值。

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.
