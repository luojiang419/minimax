# 049-Web移动端底部Dock

## 已完成内容
- Web 页面移动端改为“单功能区显示 + 底部 Dock 菜单切换”。
- 移动端 Dock 包含：生成、输出、作品三个入口。
- 桌面端三栏布局保持不变。
- 移动端不再把生成参数、输出、作品管理纵向硬塞在同一屏，避免小屏显示不完整。
- 点击“开始生成”并通过校验后，会自动切到输出面板，生成等待状态更自然。
- 点击历史作品播放时，会自动切到输出面板。
- 更新 `index.html` 中 CSS/JS 版本参数为 `20260806-mobile-dock`，避免浏览器误用旧缓存。
- 已完成大模块源码备份：`backup/v028-web-mobile-dock`。
- 已新增避坑记录：`避坑指南/025-非Git项目用快照备份替代gitdiff.md`。

## 当前修改模块
- `web/index.html`
- `web/styles.css`
- `web/app.js`
- `避坑指南/025-非Git项目用快照备份替代gitdiff.md`

## 具体修改的代码前后对比

### `web/index.html`

修改前：

```html
<body>
  <main class="shell">
    <section class="panel controls">
```

修改后：

```html
<body data-mobile-section="create">
  <main class="shell">
    <section class="panel controls" data-mobile-section="create">
```

修改前：

```html
<section class="panel preview-panel">
...
<section class="panel works-panel">
```

修改后：

```html
<section class="panel preview-panel" data-mobile-section="output">
...
<section class="panel works-panel" data-mobile-section="works">
```

新增：

```html
<nav class="mobile-dock" aria-label="移动端功能区">
  <button class="mobile-dock-button active" type="button" data-mobile-target="create" aria-pressed="true">
    <span class="dock-icon dock-create" aria-hidden="true"></span>
    <span>生成</span>
  </button>
  <button class="mobile-dock-button" type="button" data-mobile-target="output" aria-pressed="false">
    <span class="dock-icon dock-output" aria-hidden="true"></span>
    <span>输出</span>
  </button>
  <button class="mobile-dock-button" type="button" data-mobile-target="works" aria-pressed="false">
    <span class="dock-icon dock-works" aria-hidden="true"></span>
    <span>作品</span>
  </button>
</nav>
```

### `web/styles.css`

修改前：

```css
@media (max-width: 760px) {
  .shell {
    grid-template-columns: 1fr;
    grid-template-rows: minmax(0, 1.1fr) minmax(0, 0.95fr) minmax(0, 0.95fr);
    gap: 10px;
    padding: 10px;
  }
}
```

修改后：

```css
@media (max-width: 760px) {
  .shell {
    display: block;
    height: 100dvh;
    padding: 10px 10px var(--mobile-dock-space);
    overflow: hidden;
  }

  .shell > .panel[data-mobile-section] {
    display: none;
    height: calc(100dvh - 20px - var(--mobile-dock-space));
    min-height: 0;
    overflow: hidden;
  }

  body[data-mobile-section="create"] .controls,
  body[data-mobile-section="output"] .preview-panel,
  body[data-mobile-section="works"] .works-panel {
    display: flex;
  }
}
```

新增：

```css
.mobile-dock {
  position: fixed;
  left: 10px;
  right: 10px;
  bottom: calc(10px + env(safe-area-inset-bottom));
  height: 62px;
  display: grid;
  grid-template-columns: repeat(3, minmax(0, 1fr));
}
```

### `web/app.js`

修改前：

```js
const workMenuLayer = document.querySelector("#workMenuLayer");
```

修改后：

```js
const workMenuLayer = document.querySelector("#workMenuLayer");
const mobileDockButtons = document.querySelectorAll("[data-mobile-target]");
```

新增：

```js
function setMobileSection(section) {
  document.body.dataset.mobileSection = section;
  mobileDockButtons.forEach((button) => {
    const isActive = button.dataset.mobileTarget === section;
    button.classList.toggle("active", isActive);
    button.setAttribute("aria-pressed", String(isActive));
  });
  closeWorkMenus();
}
```

生成流程修改后：

```js
setMobileSection("output");
jobText.textContent = "正在提交新任务...";
```

历史作品播放修改后：

```js
function playWorkInOutput(src) {
  if (!src) return;
  setMobileSection("output");
```

## 验证记录
- `node --check web\app.js`：通过。
- `http://127.0.0.1:7860/`：返回 200。
- 首页包含 `styles.css?v=20260806-mobile-dock`、`app.js?v=20260806-mobile-dock`、`body data-mobile-section="create"`。
- 新版 `styles.css` 包含移动端 Dock 和 `body[data-mobile-section="..."]` 单面板显示规则。
- 新版 `app.js` 包含 `setMobileSection("output")`，生成和历史播放都会自动进入输出区。

## 待办清单（未完成）
- 暂无。本次移动端 Dock 改造已完成。

## 下一步要做什么
- 在手机浏览器或开发者工具移动端视口刷新 `http://127.0.0.1:7860/`，确认底部 Dock 切换手感。
- 如后续需要进一步提升“生成体验”，可把输出面板中的等待状态升级为更精细的阶段进度和可折叠日志入口。
