# 026-移动端Dock显示规则要压过隐藏规则

## 问题
移动端 Dock 已显示，但上方功能区为空白。

## 原因
隐藏所有移动端面板的规则：

```css
.shell > .panel[data-mobile-section] {
  display: none;
}
```

优先级高于原显示规则：

```css
body[data-mobile-section="create"] .controls {
  display: flex;
}
```

因此当前面板仍被 `display: none` 隐藏。

## 修复方式
显示规则需要包含 `.shell >`、面板类名和 `[data-mobile-section]`，确保能覆盖隐藏规则：

```css
body[data-mobile-section="create"] .shell > .controls[data-mobile-section],
body[data-mobile-section="output"] .shell > .preview-panel[data-mobile-section],
body[data-mobile-section="works"] .shell > .works-panel[data-mobile-section] {
  display: flex;
}
```

## 后续避免
- 写移动端 tab/dock 切换时，先对比隐藏规则与显示规则的 CSS 优先级。
- 修改 CSS 后同步更新资源版本参数，避免移动端浏览器缓存旧样式。
