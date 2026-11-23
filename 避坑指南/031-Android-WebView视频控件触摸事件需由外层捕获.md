# Android WebView 视频控件触摸事件需由外层捕获

## 现象

网页将 `touchstart` / `touchend` 直接绑定到 `<video controls>` 后，Android WebView 中用户左右滑动视频没有触发作品切换。

## 原因

Android WebView 的原生视频控制层可能优先处理触摸，直接绑定在 `<video>` 的事件不能作为稳定入口。

## 处理方式

- 把事件监听放到包含视频的 `.stage` 容器。
- 使用 `{ capture: true, passive: true }` 在事件传播捕获阶段接收。
- 优先使用 `PointerEvent`，触摸事件仅作为旧环境回退。
- 对播放区设置 `touch-action: pan-y`，把横向手势交给应用逻辑，同时不干扰纵向操作。

## 后续规则

WebView 中对原生控件叠层的手势功能，优先在外层容器捕获 PointerEvent，不能只依赖控件自身的 touch 事件。

