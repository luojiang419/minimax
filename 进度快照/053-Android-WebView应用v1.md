# 053-Android-WebView应用v1

## 已完成内容

- 新增 `android-app/` 独立 Android 工程，应用名为 MiniMax H3。
- 应用启动后固定打开 `http://115.231.35.105:7866/`，可直接复用既有移动端底部 Dock 生成体验。
- WebView 已开启 JavaScript、DOM Storage 和内容访问，支持网页正常运行。
- 参考图上传已接入原生文件选择器，支持单张及多张图片回传给网页。
- 视频下载交给 Android 系统下载管理器；返回键优先回退网页历史。
- 增加加载进度与网络错误重试页面。
- 已允许 HTTP 明文访问，避免 Android 9+ 拦截内网穿透地址。
- 已生成 Gradle Wrapper、调试 APK，并保存 Android 模块源码备份。

## 当前修改模块

- `android-app/settings.gradle`
- `android-app/build.gradle`
- `android-app/app/build.gradle`
- `android-app/app/src/main/AndroidManifest.xml`
- `android-app/app/src/main/java/com/minimax/h3/MainActivity.java`
- `android-app/app/src/main/res/`
- `release/MiniMax-H3-Android-v1.0.0-debug.apk`
- `backup/v029-android-webview-app/`

## 具体修改的代码前后对比

### Android 工程

修改前：项目没有 Android 客户端工程。

修改后：新增 WebView 容器，服务地址集中在一个常量中：

```java
private static final String APP_URL = "http://115.231.35.105:7866/";
webView.loadUrl(APP_URL);
```

### 参考图选择

修改前：浏览器外壳没有原生文件选择回调。

修改后：WebView 的文件选择请求打开系统图片选择器，并将单张/多张 `Uri` 回传：

```java
picker.setType("image/*");
picker.putExtra(Intent.EXTRA_ALLOW_MULTIPLE,
        fileChooserParams.getMode() == FileChooserParams.MODE_OPEN_MULTIPLE);
```

### HTTP 支持

修改前：没有 Android 网络策略。

修改后：清单和网络策略允许当前 HTTP 内网穿透地址：

```xml
android:networkSecurityConfig="@xml/network_security_config"
android:usesCleartextTraffic="true"
```

## 验证记录

- Android SDK Platform 35 和 Build Tools 安装完成。
- `gradle --no-daemon assembleDebug`：通过，32 个任务完成。
- `aapt dump badging`：包名 `com.minimax.h3`，版本 `1.0.0 (1)`，应用名 `MiniMax H3`。
- `apksigner verify --verbose`：APK v2 签名通过。
- 公网服务地址从当前机器请求返回 `502 Bad Gateway`；这不影响 APK 构建，但会影响真机首次加载，需先恢复内网穿透服务。

## 待办清单（未完成）

- [ ] 在 Android 真机安装并确认图片选择、生成、视频下载完整可用。
- [ ] 恢复公网内网穿透地址后，再做真机网络加载验收。
- [ ] 若准备对外分发，生成正式签名的 release APK / AAB。

## 下一步要做什么

1. 确认 `http://115.231.35.105:7866/` 不再返回 502。
2. 安装 `release/MiniMax-H3-Android-v1.0.0-debug.apk` 到 Android 7.0+ 手机。
3. 上传一张或多张参考图，执行一次生成并下载作品，完成真机验收。

## 已知问题与恢复说明

- 当前 APK 为调试签名，Android 首次安装可能需要用户允许“安装未知应用”。
- 应用强依赖外网可访问的 Web 服务；地址不可用时会显示“重新连接”页，不会产生空白页面。
- Android SDK 工具下载在 `.tmp/android-build`，在发布文件确认后可清理；Gradle Wrapper 已保留在 `android-app/`，无需保留这份临时工具。

