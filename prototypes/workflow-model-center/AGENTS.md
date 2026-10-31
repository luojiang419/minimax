# Prototype Instructions

## 用户已确认的界面偏好（2026-10-31）

- 所有设置子页面左上角都不显示面包屑、与左侧栏重复的页面标题和副标题，直接展示内容，避免占用垂直空间。
- 主操作按钮合并至现有内容工具栏：创建工作流放工作流库工具栏；引用本地模型放基础工作流行；下载设置放模型库目录行。
- 顶部的默认工作流下拉与操作工具栏需要固定显示，滚动内容时仍可操作；下载页顶部筛选和批量操作也遵循此规则。
- 下载目录提供“选择文件夹”，读取真实本机目录并回填完整路径；支持磁盘切换、返回上级、进入子目录和取消保留原值。
- 模型位置不受工作台安装目录限制。既有完全体可留在 D 盘，附加下载可放 E 盘或其他目录；默认下载位置与每项资源的实际路径分别保存，更改默认位置不移动已有文件。
- 模型管理各组件和 LoRA 支持拖入文件 / 完整路径或选择原文件，直接引用原位置，不上传、不复制；外部模型取消引用时保留原文件。浏览器未提供拖入文件的完整路径时，要求定位原文件，不伪造路径。
- 工作流“补齐资源”点击后直接启动缺失资源下载并显示其进度；已有文件不重复下载。位置优先级为单资源指定位置、用户默认位置、后端安装目录的 models；未手动指定时读取后端实际目录，按组件类别放入子目录，禁止写死某台电脑的路径。

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.
