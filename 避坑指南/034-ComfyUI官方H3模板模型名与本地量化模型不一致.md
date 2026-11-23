# ComfyUI 官方 H3 模板模型名与本地量化模型不一致

## 现象

将官方 MiniMax H3 UI 工作流直接放入本项目后，ComfyUI 画布提示：

```text
qwen3vl_32b_minimax_h3_nvfp4_awq.safetensors 缺失
```

## 原因

官方 UI 模板引用 `nvfp4_awq` 文本编码器，本项目下载脚本和 API 动态工作流使用的是：

```text
qwen3vl_32b_minimax_h3_int8_convrot.safetensors
```

节点结构可以正常显示，但直接运行 UI 工作流会因模型名不匹配失败。

## 解决方式

`scripts/build_sage_canvas_workflow.py` 在注入 SageAttention 前递归替换官方模板中的文本编码器文件名，覆盖：

- 顶层子图控件值；
- CLIPLoader 控件值；
- 模型元数据名称和下载链接；
- 模板说明文字。

## 后续检查

每次更新官方 H3 模板后必须重新运行转换脚本，并在 ComfyUI 中实际加载 `MiniMax-H3-SageAttention`；仅验证 JSON 能解析不足以发现本地模型名不一致。
