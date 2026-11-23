# MiniMax H3 Android

这是现有 MiniMax H3 Web 服务的 Android 容器应用，启动后固定打开：

`http://115.231.35.105:7866/`

## 已集成能力

- WebView 全屏打开移动端生成界面。
- 支持 HTTP 服务地址访问。
- 参考图上传：支持单张与多张图片选择。
- 视频下载交给 Android 下载管理器。
- 返回键优先回退网页历史，网络不可用时显示重新连接页。

## 构建

使用 Android Studio 打开 `android-app` 目录，安装 Android SDK Platform 35 后执行：

```powershell
.\gradlew.bat assembleDebug
```

输出 APK：`app\build\outputs\apk\debug\app-debug.apk`

应用版本为 `1.0.0 (versionCode 1)`。服务地址位于
`app/src/main/java/com/minimax/h3/MainActivity.java` 的 `APP_URL` 常量。

