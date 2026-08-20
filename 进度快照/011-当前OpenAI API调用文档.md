# 011-当前OpenAI API调用文档

生成时间：2026-08-05 07:47  
当前模块：OpenAI API 调用文档整理  
任务目标：出具当前 OpenAI 官方 API 调用文档，方便其他用户或开发者参考调用。

## 已完成内容

1. 已使用 `openai-docs` 技能规则，查询并核对 OpenAI 官方文档来源。
2. 新增项目文档：
   - `当前OpenAI API调用文档.md`
3. 文档覆盖内容：
   - 官方入口和来源链接。
   - 当前推荐使用 Responses API 的原因。
   - API Key 和环境变量配置。
   - Python / Node.js SDK 安装。
   - 当前模型选择建议。
   - 文本生成最小调用示例。
   - 带系统指令调用示例。
   - 图片与文件输入说明。
   - 工具调用说明。
   - 结构化 JSON 输出示例。
   - 流式输出示例。
   - 图片生成调用方向。
   - 常见错误处理。
   - 对本项目 OpenAI-compatible 接口设计的参考建议。
4. 已核验文件存在：
   - 路径：`G:\data\app\minimax\当前OpenAI API调用文档.md`
   - 行数：365 行
   - 文件大小：10446 字节

## 官方资料来源

本轮参考的官方来源：

- https://developers.openai.com/api/docs
- https://developers.openai.com/api/docs/quickstart
- https://developers.openai.com/api/docs/models
- https://developers.openai.com/api/docs/guides/text
- https://developers.openai.com/api/docs/guides/tools
- https://developers.openai.com/api/docs/guides/file-inputs
- https://developers.openai.com/api/docs/guides/images-vision
- https://developers.openai.com/api/docs/guides/structured-outputs
- https://developers.openai.com/api/docs/guides/streaming-responses
- https://developers.openai.com/api/docs/guides/migrate-to-responses
- https://developers.openai.com/api/docs/assistants/migration

## 具体修改的代码前后对比

本轮没有修改源码代码，只新增 Markdown 文档。

### 新增前

项目内已有：

```text
OPENAI接口改造分析.md
```

该文件偏向“本项目是否适合改造成 OpenAI-compatible 接口”的分析，不是给其他用户直接调用 OpenAI API 的通用手册。

### 新增后

新增：

```text
当前OpenAI API调用文档.md
```

新增文档提供完整调用参考，包括鉴权、模型、Responses API、文本、文件、工具、结构化输出、流式输出、图片生成、错误处理和本项目接口设计建议。

## 待办清单

- [ ] 如果后续需要做真实 OpenAI-compatible 本地接口，新增 `/v1/*` 适配层。
- [ ] 如果后续需要开放给外部用户调用，补充本地 API Key、限流、错误码和文件大小限制。
- [ ] 如果后续要保持文档长期有效，建议每次升级 OpenAI SDK 或模型时重新核对官方文档。
- [ ] 如需 SDK 级兼容测试，再单独验证 Python / Node.js OpenAI SDK 的 `base_url` 指向本地服务后的行为。

## 下一步建议

如果继续开发，下一步建议不是继续扩写文档，而是确认接口目标：

1. 完全仿 OpenAI 官方 `/v1/*` 形态，便于复用 SDK。
2. 只提供 OpenAI 风格的本地 HTTP API，降低维护成本。

确认后再作为独立模块实现，避免把文档任务和接口实现混在一起。

## 本轮注意事项

- 当前目录不是 Git 仓库，`git diff` 无法用于本轮对比；本轮通过文件存在性、行数和内容来源完成核验。
- 本轮没有修改业务源码，因此没有创建源码备份版本。
- 未遇到编译或运行问题，不需要新增避坑指南。
