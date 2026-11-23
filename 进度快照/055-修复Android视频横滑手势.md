# 055-修复Android视频横滑手势

## 已完成内容

- 修复 Android WebView 中输出视频横滑没有触发的问题。
- 手势监听从 `<video>` 元素迁移到外层 `.stage` 播放区域，并在捕获阶段监听。
- Android WebView 优先使用 `PointerEvent` 的 `pointerdown` / `pointerup`；不支持 PointerEvent 的旧浏览器保留 `touchstart` / `touchend` 回退。
- 播放区域增加 `touch-action: pan-y`，使浏览器保留纵向操作，同时把横向滑动稳定交给切换逻辑。
- 更新静态资源版本为 `20260806-work-swipe-pointer`，确保远端 WebView 不复用上一版脚本。

## 当前修改模块

- `web/index.html`
- `web/app.js`
- `web/styles.css`

## 具体修改的代码前后对比

### 事件绑定层

修改前：直接监听视频元素的 touch 事件。

```js
video.addEventListener("touchstart", ...);
video.addEventListener("touchend", ...);
```

修改后：由播放区域以捕获阶段接收 PointerEvent，并保留旧浏览器 touch 回退。

```js
stage.addEventListener("pointerdown", (event) => {
  if (event.pointerType !== "touch") return;
  outputPointerId = event.pointerId;
  begin(event.clientX, event.clientY);
}, { passive: true, capture: true });
```

### 手势样式

修改前：输出播放区域没有声明触控方向。

修改后：

```css
.stage {
  touch-action: pan-y;
}
```

### 缓存版本

修改前：`20260806-work-swipe`。

修改后：`20260806-work-swipe-pointer`。

## 验证记录

- `node --check web\\app.js`：通过。
- `http://127.0.0.1:7860/`：200，已包含 `20260806-work-swipe-pointer`。
- `http://115.231.35.105:7866/`：200，已包含 `20260806-work-swipe-pointer`。
- 脚本已包含 `PointerEvent`、`pointerdown`、`pointerup` 与 `outputPointerId`。

## 待办清单（未完成）

- [ ] 在 Android 真机彻底重启应用后，验证作品视频区域的左右滑动。
- [ ] 若原生视频控件层仍完全吞掉 PointerEvent，下一步改为播放器外部保留窄边缘手势区，不覆盖控件。

## 下一步要做什么

1. 从系统任务列表彻底划掉 MiniMax H3 Android 应用。
2. 重新打开应用，进入“作品”并点开任一作品。
3. 在视频画面中部左右滑动，确认左滑下一条、右滑上一条。

## 已知问题与恢复说明

- APK 直接加载远端网页，本次修复不需重新构建 APK。
- 若用户应用进程未退出，已打开的旧页面不会自动热替换脚本；必须重新打开应用或刷新页面。

