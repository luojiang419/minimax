# 005-hidden属性被CSS显示规则覆盖

## 问题现象

Web 页面里已经通过 JS 设置了元素的 `hidden` 属性，但元素仍然显示在页面上。

本次具体表现：

- 点击“多参考图”模式后，首尾帧上传区仍然显示。
- 用户在“首帧参考图”区域选了图片，但提交时多参考图模式仍提示“至少需要上传 1 张参考图”。

## 根因

HTML 的 `hidden` 属性依赖默认样式隐藏元素，但项目 CSS 中存在：

```css
.upload-grid {
  display: grid;
}
```

当显式类选择器设置了 `display` 后，可能覆盖浏览器默认的 `[hidden] { display: none; }`，导致带 `hidden` 属性的 `.upload-grid` 仍按 grid 显示。

## 修复方式

在全局 CSS 中补充：

```css
[hidden] {
  display: none !important;
}
```

## 后续避坑

- 新增可隐藏面板、弹窗、菜单时，不要只依赖浏览器默认 `[hidden]` 样式。
- 如果某个元素同时有 `hidden` 属性和 `display: grid/flex/block` 类规则，优先检查是否缺少全局 `[hidden]` 规则。
- 遇到“状态已切换但旧 UI 还显示”的问题，先检查 CSS display 覆盖，再检查 JS 状态。
