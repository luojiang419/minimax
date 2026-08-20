# ComfyUI 扩展载入工作流需避开标签恢复竞态

## 现象

扩展调用 `app.loadGraphData` 后已经创建了目标工作流标签，但界面仍停留在原来的空白或历史标签，看起来像没有载入。

## 原因

ComfyUI 前端初始化时会恢复上次打开的工作流标签。如果在扩展 `afterConfigureGraph` 钩子内部同步载入目标工作流，外层恢复流程结束后可能再次把旧标签设为当前标签。

## 解决方式

在第一次 `afterConfigureGraph` 时只登记载入任务，通过 `window.setTimeout(..., 0)` 延迟到下一轮事件循环，再调用：

```javascript
await app.loadGraphData(workflow, true, false, workflowTitle);
```

同时用 `isLoading`、`isLoaded` 防止递归配置图时重复载入。

## 验收注意

不能只检查工作流标签是否存在，还必须确认至少一项：

- 页面标题已变为目标工作流；
- 目标标签 `aria-pressed=true`；
- 实际截图中画布存在节点。

仅设置“载入完成”标记无法证明工作流已经切到前台。
