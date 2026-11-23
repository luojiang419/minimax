# 068 - 打开 ComfyUI 画布并保存可视工作流

生成时间：2026-08-08 09:39

## 已完成内容

- 在“打开工作台”右侧新增“打开画布”按钮。
- 新增 `open_canvas` Tauri 命令，打开官方 ComfyUI 地址 `http://127.0.0.1:8188`。
- 点击按钮时通过 Web 后端自动启动并检查 ComfyUI，无需先生成视频；Web 服务未启动时给出明确提示。
- 新增可复现的官方工作流转换脚本，将 SageAttention 节点插入 H3 模型到 BasicGuider 的路径。
- 生成可见工作流并同步到 ComfyUI 用户工作流目录，名称为 `MiniMax-H3-SageAttention`。
- 环境准备脚本会在更新官方工作流后自动重新生成 SageAttention 可视工作流。
- 可视工作流把官方模板的 `nvfp4_awq` 文本编码器改为项目实际安装的 `int8_convrot`，避免画布模型缺失提示。

## 当前模块和修改文件

- 当前模块：控制面板画布入口与可视化工作流。
- `control-panel/src/index.html`
- `control-panel/src/main.js`
- `control-panel/src-tauri/src/main.rs`
- `scripts/build_sage_canvas_workflow.py`
- `scripts/prepare_env.ps1`
- `workflows/video_minimax_h3_sage_attention.json`
- `vendor/ComfyUI/user/default/workflows/MiniMax-H3-SageAttention.json`

## 代码前后对比 / Diff

修改前：控制面板只能打开 7860 工作台，ComfyUI 中没有可直接查看的 SageAttention 接线。

修改后：

```text
UNETLoader → Patch Sage Attention KJ → BasicGuider
     └──────────────────────────────→ BasicScheduler
```

`打开画布` 调用 `/api/comfy/start`，确认节点可用后再打开画布；打开后可从工作流列表选择 `MiniMax-H3-SageAttention`。

## 验证命令与结果

```text
build_sage_canvas_workflow.py：生成两份一致工作流
工作流连线断言：6 -> 119 -> 16，通过
node --check：通过
cargo fmt -- --check：通过
cargo test -q：1 passed
Python 单元测试：4 passed
```

## 待办清单

- [ ] 重启 ComfyUI 并确认 KJNodes/SageAttention 节点实际注册。
- [ ] 验证画布用户工作流可被 ComfyUI 枚举。
- [ ] 版本递增到 0.2.11 并构建发布包。
- [ ] 完成源码变更备份与临时缓存清理。

## 下一步

统一重启后端与 ComfyUI，调用 `object_info` 验证真实节点，再进行 UI 与发布构建检查。

## 已知避坑和恢复说明

- API 动态 prompt 不会自动出现在 ComfyUI 当前画布，因此另存了一份 UI 格式工作流供人工核对。
- BasicScheduler 保持连接原始模型；SageAttention 只接到采样引导路径，与实际 API prompt 一致。
