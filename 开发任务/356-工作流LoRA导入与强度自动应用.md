# 工作流 LoRA 导入与强度自动应用

当前状态：修复 c8edca49 已更新到本机 0.4.197 并重新启动。分支为 `fix/workflow-lora-import`。后续累计发布时纳入。
最近验证：Edge 实际文件选择器、浏览器无路径拖放、自动保存、刷新回读及生成图的强度传递。使用合成权重验证链路，未执行 GPU 推理。

点击添加原先只插入空行，浏览器无法匹配文件路径时还会打开二次定位窗口。工作流编辑器现在直接选取或接收文件。可访问原路径时沿用原文件，浏览器提供文件内容时按内容摘要存入模型目录，兼容性检查复用已有模型识别。工作流中的 LoRA 列表、启用状态和强度自动保存，生成使用该工作流时读取已保存设置。

验证命令为 `.venv/Scripts/python -m pytest -q tests/test_workflow_lora_import.py tests/test_external_models.py tests/test_workflow_center.py`，共 57 项通过。

2026-11-28 本机安装验证：以 0.4.197 正式源码 eb5cc1f8 构建桌面程序并替换本地 EXE，SHA-256 为 82f9f8f08a8ccb4c921e7a69f66ae4cfe3e7c98d23cd31be8ac4022ac5381d68。已从安装目录启动桌面及本地服务，在实际工作台网页点击添加成功打开系统文件选择器，未出现二次定位框。网页文件与磁盘一致，服务已加载上传接口。未发布线上更新。

[CODEX_LONG_TASK_CONTINUE_V3]
