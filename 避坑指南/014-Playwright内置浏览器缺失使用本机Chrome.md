# 014-Playwright内置浏览器缺失使用本机Chrome

生成时间：2026-08-05

## 问题现象

使用 Codex 工作区依赖里的 Playwright 包启动 Chromium 时失败：

```text
browserType.launch: Executable doesn't exist at ... chrome-headless-shell.exe
Looks like Playwright was just installed or updated.
Please run: npx playwright install
```

## 根因

当前环境有 Playwright Node 包，但没有下载 Playwright 自带的浏览器二进制。

## 解决方式

不额外联网安装浏览器，直接指定本机 Chrome 可执行文件：

```javascript
const browser = await chromium.launch({
  headless: true,
  executablePath: "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
});
```

## 后续避坑

- Web 页面自动化验证时，先检查本机 Chrome 或 Edge 路径。
- 如果 Playwright 包存在但内置浏览器缺失，优先用 `executablePath` 指向本机浏览器。
- 不要为了简单页面验证临时执行 `npx playwright install`，避免额外网络和缓存占用。

