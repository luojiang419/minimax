# 069 - SageAttention 集成与控制面板发布完成

生成时间：2026-08-08 09:52

## 已完成内容

- SageAttention 2.2.0、Triton Windows 3.6.0、固定提交 KJNodes 已安装并验证。
- H3 API 工作流按控制面板开关动态接入 `PathchSageAttentionKJ`，默认开启，关闭后恢复标准 Attention。
- 控制面板设置页已增加 SageAttention 开关并完成真实关→开持久化测试，最终保持开启。
- “打开工作台”右侧已增加“打开画布”；点击后自动启动/检查 ComfyUI 并打开官方 8188 页面。
- ComfyUI 已保存并实际加载 `MiniMax-H3-SageAttention` 用户工作流。
- 可视工作流已改用项目实际安装的 `int8_convrot` 文本编码器，不再提示模型缺失。
- 控制面板版本递增至 0.2.11，发布文件已构建并启动。
- 创建 `backup/v032-sageattention-control-panel/变更说明.md` 和避坑指南 034。

## 当前模块和修改文件

- 当前模块：全局回归、发布与运行验证，已完成。
- Python：`app/config.py`、`app/comfy_client.py`、`app/h3_workflow.py`、`app/jobs.py`、`app/server.py`
- 测试：`tests/__init__.py`、`tests/test_sage_attention.py`
- 安装/工作流：`scripts/prepare_env.ps1`、`scripts/build_sage_canvas_workflow.py`、两份 Sage 工作流 JSON
- 控制面板：HTML、CSS、JS、Rust 主程序及 0.2.11 版本文件
- 发布：`release/MiniMax-H3-Control-v0.2.11.exe`、`release/MiniMax-H3-Control.exe`

## 代码前后对比 / Diff

修改前：

```text
UNETLoader → BasicGuider
控制面板：无生成加速设置、无 ComfyUI 画布入口
```

修改后（Sage 开启）：

```text
UNETLoader → Patch Sage Attention KJ → BasicGuider
设置 → 生成加速 → SageAttention
打开工作台 | 打开画布
```

采样步数没有被减少；加速来自注意力算子替换。

## 验证命令与结果

```text
Python unittest：4 passed
Rust test：1 passed
pip check：No broken requirements found
Python compileall、Node syntax、Rust fmt、prepare_env.ps1 parser：通过
ComfyUI 8188：正在监听
Web 7860：正在监听
object_info/PathchSageAttentionKJ：已注册，包含 auto
userdata workflows：包含 MiniMax-H3-SageAttention.json
api/status：sage_attention_enabled=true，sage_attention_ready=true
发布文件 ProductVersion/FileVersion：0.2.11
```

## 待办清单（未完成）

- 无功能或发布待办。
- 可选维护：本次待删除的下载包和截图已精确限定在 `.tmp`，但当前环境安全策略拒绝删除命令；整个 `.tmp` 约 1.2 GB，仍低于 20 GB 上限。

## 下一步

直接使用 0.2.11 控制面板生成；需要核对接线时点击“打开画布”，在工作流列表打开 `MiniMax-H3-SageAttention`。

## 已知避坑和恢复说明

- KJNodes 的 Sage 类名确为历史拼写 `PathchSageAttentionKJ`，不要擅自改成 `Patch...`。
- API prompt 与 UI 工作流是两种格式；两者均已接入，不能只看画布判断 API 是否生效。
- 画布工作流源于官方模板，但会由转换脚本替换本地文本编码器并注入 Sage 节点。
