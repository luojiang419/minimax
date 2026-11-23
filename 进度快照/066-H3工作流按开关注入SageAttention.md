# 066 - H3 工作流按开关注入 SageAttention

生成时间：2026-08-08 09:29

## 已完成内容

- Python 服务读取 `config/control-panel-settings.json` 中的 `sage_attention_enabled`。
- 设置缺失、旧配置无该字段或配置损坏时默认开启，布尔值 `false` 可明确关闭。
- 开启时动态 prompt 新增 `PathchSageAttentionKJ`，模式固定为 `auto`，不启用 `torch.compile`。
- 仅将 `BasicGuider` 改接 Sage 模型；`BasicScheduler` 仍连接原始 `UNETLoader`。
- ComfyUI 节点健康检查按当前设置或队列 prompt 的实际使用情况要求 Sage 节点，避免开关变化造成错配。
- 新增 4 项单元测试覆盖配置读取和开/关工作流接线。

## 当前模块和修改文件

- 当前模块：动态 H3 工作流与后端能力检查。
- `app/config.py`
- `app/h3_workflow.py`
- `app/comfy_client.py`
- `tests/__init__.py`
- `tests/test_sage_attention.py`

## 代码前后对比 / Diff

修改前：

```python
"16": {"class_type": "BasicGuider", "inputs": {"model": ["6", 0]}}
```

修改后：

```python
guider_model = ["7", 0] if use_sage_attention else ["6", 0]
prompt["7"] = {
    "class_type": "PathchSageAttentionKJ",
    "inputs": {"model": ["6", 0], "sage_attention": "auto", "allow_compile": False},
}
# BasicScheduler 仍为 ["6", 0]，BasicGuider 开启时为 ["7", 0]
```

## 验证命令与结果

```text
python -m unittest discover -s tests -v
Ran 4 tests ... OK

python -m compileall -q app tests
通过

多参考 prompt 检查：
scheduler ['6', 0]
guider ['7', 0]
reference MiniMaxH3ReferenceToVideo
```

## 待办清单

- [ ] 控制面板设置页增加并持久化 SageAttention 开关。
- [ ] “打开画布”按钮及 Rust 命令。
- [ ] 保存可在官方画布中查看的 Sage 工作流。
- [ ] 重启 ComfyUI 后检查 `/object_info`，做真实 prompt 验证。
- [ ] 版本递增、构建、备份和缓存清理。

## 下一步

修改 Tauri 控制面板设置结构与 UI，保存开关并提示“下一次生成生效”。

## 已知避坑和恢复说明

- KJNodes 的内部 `class_type` 拼写确实是 `PathchSageAttentionKJ`，显示名才是 `Patch Sage Attention KJ`；API prompt 必须使用内部拼写。
- 关闭设置即可恢复原工作流连接，不需要卸载依赖。
