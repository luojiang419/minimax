# [CODEX_LONG_TASK_CONTINUE_V3] Topaz 默认超分参数设置

- 当前状态：中文弹窗、持久化、旧配置兼容与执行透传已完成；真实 Topaz 超分及界面验证通过。
- 下一步：后续正常构建包含本次源代码；本任务无需发布安装包。
- TODO：无功能剩余项。
- 最近验证：119 项相关 Python 测试、2 项 Node 超分运行时测试通过；Ruff、JavaScript 语法与 diff 空白检查通过。浏览器实测保存回显、取消、恢复默认、失败恢复、模型选择、音频联动、Escape 关闭以及 375/640 像素宽度无横向溢出。
- branch/commit：`feat/topaz-default-parameters`，见本文件所在功能提交；当天 GitHub 同步检查已完成，本次仅本地提交，未推送。
- 阻塞：本功能无阻塞。扩展 API 检查 8 通过、2 项受工作区既有差异影响失败，详见下文；保留其他任务全部改动。

## 目标与验收

选择 Topaz 时显示“默认超分参数设置”按钮，弹窗内所有调节项、选项与说明使用中文。覆盖当前经典超分接口的图像增强、颗粒、计算资源与视频/音频输出设置；输出沿用工作台 2× 流程，尺寸自动计算。模型专用参数是否生效由 Topaz 模型决定，星光仍遵循原有兼容范围。

弹窗支持保存、取消和恢复默认；保存后重开及重新加载能够恢复，参数用于历史作品与克隆生成后超分。旧配置无新增参数时继续沿用当前默认值；非法值不得破坏原配置。同步桌面源到 Web，检查窄窗口滚动、键盘关闭和保存失败状态。不修改用户实际配置、不递增版本、不打包发布。

## 交付与验证证据

- `app/topaz_parameters.py`：统一提供 22 项中文参数描述、默认值与严格类型/范围校验，包含增强、颗粒、资源、视频/音频四组；固定 2× 和模型仍由工作台管理。
- `app/upscale_settings.py`：新增 `topaz_parameters`，旧配置自动补全；检查接口返回中文参数定义供前端生成表单，原子保存逻辑继续生效。
- `app/topaz_upscale.py`、`app/topaz_video.py`：实际执行读取保存参数；依据本机帮助修正颗粒强度范围为 0–1，补齐颗粒类型/粗糙度，并处理 FFmpeg 嵌套字典冒号转义。
- 桌面 `upscale-settings.js` 与 `index.html`：仅 Topaz 显示入口；弹窗包含模型、滑块/数值输入、中文说明、固定头尾、恢复默认与取消，保存成功才关闭。音频直拷/移除时禁用无效的音频码率控件。对应 Web 页面/模块及清单条目已同步，未覆盖其他 Web 文件中的已有工作。
- Python 覆盖旧配置迁移、非法参数保护、数值边界、API 获取/保存、执行命令透传、克隆/历史超分与 VOSR 兼容。浏览器回归脚本已补充新增交互断言；本轮界面实测使用 Browser 连接正式 HTML 和模块、隔离的模拟桥，未运行独立 Playwright 测试脚本。

真实 Topaz：隔离目录先保存并重新加载参数，使用 Proteus `prob-4`，降噪 0.25、细节 0.1、颗粒 0.2、灰色颗粒、粗糙度 0.4、显存 0.8、高质量 H.265、保留原音轨。320×180 / 4 帧 / 4 fps / 1 秒输入得到 640×360 / 4 帧 / 4 fps / 1 秒 HEVC 输出和 AAC 音频，完整解码通过，原片 SHA-256 不变。证据保存在 `outputs/topaz-parameters-validation/report.json`、`streams.json`、`output.mp4`、`dialog-desktop.jpg`。测试输入编码最初使用本机 Topaz 不包含的 `libx264` 而失败，改用已有的 `h264_nvenc` 后完成验证，未改动产品编码支持范围。

验证命令：

```powershell
python -m pytest tests/test_topaz_video.py tests/test_upscale_settings.py tests/test_upscale_task.py tests/test_clone_center.py tests/test_video_names.py -q
python -m pytest tests/test_vosr2.py -q
node --test tests/test_upscale_runtime.mjs
python -m ruff check app/topaz_parameters.py app/topaz_video.py app/topaz_upscale.py app/upscale_settings.py tests/test_upscale_settings.py tests/test_topaz_video.py tests/test_topaz_settings_browser.py
```

上述测试分批运行，累计 119 项不同 Python 用例通过。`tests/test_browser_workbench_api.py` 扩展检查得到 8 通过、2 失败：`test_shared_page_and_runtime_are_exact_generated_source` 受既有 Web 多文件同步差异影响；`test_custom_default_steps_persist_and_invalid_values_leave_them_unchanged` 因现有 `app/browser_settings.py` 只接受 8/12/16 而失败。本任务未改动这些文件。提交时 Web HTML/manifest 使用局部暂存，避免把已有步数、版本及其他资源变化一并提交。
