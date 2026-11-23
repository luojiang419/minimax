# 050-修复移动端Dock空白页

## 已完成内容
- 修复移动端访问页面只显示底部 Dock、上方功能区空白的问题。
- 原因是 CSS 隐藏规则 `.shell > .panel[data-mobile-section]` 的优先级高于显示规则，导致当前面板仍然保持 `display: none`。
- 已提高移动端当前面板显示规则的选择器优先级。
- 更新 `index.html` 中 CSS/JS 版本参数为 `20260806-mobile-dock-fix`，避免浏览器继续使用旧缓存。

## 当前修改模块
- `web/styles.css`
- `web/index.html`

## 具体修改的代码前后对比

### `web/styles.css`

修改前：

```css
body[data-mobile-section="create"] .controls,
body[data-mobile-section="output"] .preview-panel,
body[data-mobile-section="works"] .works-panel {
  display: flex;
}
```

修改后：

```css
body[data-mobile-section="create"] .shell > .controls[data-mobile-section],
body[data-mobile-section="output"] .shell > .preview-panel[data-mobile-section],
body[data-mobile-section="works"] .shell > .works-panel[data-mobile-section] {
  display: flex;
}
```

### `web/index.html`

修改前：

```html
<link rel="stylesheet" href="/assets/styles.css?v=20260806-mobile-dock" />
...
<script src="/assets/app.js?v=20260806-mobile-dock"></script>
```

修改后：

```html
<link rel="stylesheet" href="/assets/styles.css?v=20260806-mobile-dock-fix" />
...
<script src="/assets/app.js?v=20260806-mobile-dock-fix"></script>
```

## 验证记录
- `node --check web\app.js`：通过。
- `http://127.0.0.1:7860/`：返回 200。
- 首页已返回 `20260806-mobile-dock-fix`。
- 新版 CSS 已返回更高优先级的当前面板显示规则。

## 待办清单（未完成）
- 暂无。本次空白页问题已修复。

## 下一步要做什么
- 手机端强制刷新 `http://127.0.0.1:7860/`。
- 如果浏览器仍显示旧页面，清理该站点缓存或在地址后临时加 `?v=fix` 刷新。
