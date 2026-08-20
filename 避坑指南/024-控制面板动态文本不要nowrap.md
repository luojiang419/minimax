# 024-控制面板动态文本不要nowrap

## 问题
控制面板的 H3 节点错误信息、队列状态、地址或资源数值可能变长。若动态文本使用 `white-space: nowrap`、固定 `max-width` 或 flex 行内强行右对齐，就会在窗口宽度不足时溢出面板。

## 原因
状态面板旧实现：
```css
.health-list div {
  display: flex;
  justify-content: space-between;
}

.health-list strong {
  max-width: 56%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
```

当 H3 节点返回 `ComfyUI 未连接: [WinError 10061] ...` 这类长文本时，右侧 `strong` 只能横向扩张或被裁剪，视觉上会冲出面板。

## 避免方式
- 动态状态行优先使用 grid：
```css
grid-template-columns: minmax(76px, max-content) minmax(0, 1fr);
```
- 右侧文本必须允许换行：
```css
min-width: 0;
white-space: normal;
overflow-wrap: anywhere;
word-break: break-word;
```
- 小窗口下直接单列：
```css
@media (max-width: 560px) {
  .health-list div {
    grid-template-columns: 1fr;
  }
}
```

## 排查方法
```powershell
rg -n "white-space:\s*nowrap|text-overflow:\s*ellipsis|max-width:\s*56%" control-panel/src/styles.css
```

状态文字区域不应再命中这些旧约束。
