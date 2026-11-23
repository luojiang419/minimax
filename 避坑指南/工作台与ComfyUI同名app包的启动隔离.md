# 工作台与 ComfyUI 同名 app 包的启动隔离

表现：使用 `python -m app.workflow_runtime` 再通过 `runpy.run_path` 启动 ComfyUI 时，启动阶段报 `ModuleNotFoundError: No module named 'app.logger'`。调整 `sys.path` 到 ComfyUI 在前仍不能解决。

根因：工作台启动器已经将本项目 `app` 和 `app.*` 放入 `sys.modules`；ComfyUI 也有自己的 `app` 包。Python 优先复用已加载模块，导致 ComfyUI 的 `app.logger` 在工作台包中查找。

解决：扩展后端使用独立子进程。读取启动配置、准备路径和 `sys.argv` 后，在该子进程中清理 `sys.modules` 里的工作台 `app` / `app.*`，再进入 ComfyUI 的 `main.py`。不要在 Web 主进程中清理这些模块，否则会破坏正在运行的 API。

验证：2026-10-31，修复后通过工作台任务入口真实执行 Krea 多阶段、ZIT 图生图及 ZIB→ZIT；主服务复验也生成成功。记录位于 `outputs/workflow-recipe-validation/`。首次启动失败记录保留为 `krea-first-start-failure.json`。
