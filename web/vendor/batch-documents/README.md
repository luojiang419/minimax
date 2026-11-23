# 批量需求文档解析依赖

- fflate 0.8.3：`npm fflate@0.8.3` 的 `esm/browser.js`，保存为 `fflate.mjs`。MIT，许可证见 FFLATE-LICENSE.txt。上游：https://github.com/101arrowz/fflate
- PDF.js 6.4.299：`npm pdfjs-dist@6.4.299` 的 `build/pdf.min.mjs`、`build/pdf.worker.min.mjs`，保存为 `pdf.mjs`、`pdf.worker.mjs`。Apache-2.0，许可证见 PDFJS-LICENSE.txt。文档：https://mozilla.github.io/pdf.js/examples/
- 原样保留上游代码与版权。模块与 Worker 一同打入桌面及 Web 静态包，不依赖运行时 CDN、不新增 Python 依赖。只解析用户导入的文档，PDF 不渲染脚本。
