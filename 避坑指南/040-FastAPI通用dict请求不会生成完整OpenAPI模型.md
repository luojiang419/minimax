# FastAPI 通用 dict 请求不会生成完整 OpenAPI 模型

## 现象

`POST /api/generate` 的函数参数声明为 `payload: dict`。Swagger 只能显示一个通用 JSON object，无法自动展示业务字段、枚举、Base64 图片对象和约束。

## 原因

FastAPI 只有在请求体使用明确的 Pydantic 模型时，才能生成完整的 OpenAPI schema。当前参数校验位于 `sanitize_request` 和图片归档函数中，OpenAPI 无法静态推断。

## 当前解决方案

- 以 `API文档-云端调用.md` 作为开发者主要接入规范。
- Swagger 用于查看路由、multipart 表单和在线响应，不作为 JSON 生成参数的完整定义。
- 文档通过源码路由覆盖检查和实际工作流构建验证。

## 后续可选改进

如果未来把 API 作为正式多租户服务，应为 JSON 请求、Job、作品和错误响应建立 Pydantic 模型，并在路由上声明 `response_model`，让 OpenAPI 成为机器可读的完整契约。
