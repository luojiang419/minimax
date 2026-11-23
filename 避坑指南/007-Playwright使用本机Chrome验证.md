# 007-Playwright使用本机Chrome验证

生成时间：2026-08-05

## 问题现象

使用 Node REPL 导入 `playwright` 成功，但启动默认 Chromium 失败：

```text
Executable doesn't exist at C:\Users\jiang\AppData\Local\ms-playwright\chromium_headless_shell-1200\chrome-headless-shell-win64\chrome-headless-shell.exe
```

原因是 Playwright 包已安装，但它自带的浏览器二进制没有下载。

## 本次解决方式

不额外下载浏览器，直接复用本机已安装 Chrome：

```text
C:\Program Files\Google\Chrome\Application\chrome.exe
```

Playwright 启动参数：

```js
await chromium.launch({
  headless: true,
  executablePath: "C:\\Program Files\\Google\\Chrome\\Application\\chrome.exe",
});
```

## 后续避坑

- 做本地 Web UI 验证时，优先检查本机 Chrome 是否存在。
- 如果 REPL 报 `Identifier has already been declared`，说明上一次变量还保留；改用新的变量名或 `var` 复用，不要重新声明同名 `const`。
- 当前项目无需为了 UI 验证运行 `npx playwright install`，避免额外下载大体积浏览器文件。
