# 当前 OpenAI API 调用文档

生成日期：2026-08-05  
用途：给项目内其他用户或开发者快速了解当前 OpenAI API 的主流调用方式，并作为后续做 OpenAI-compatible 接口时的参考。

> 注意：OpenAI 模型、能力和接口会持续更新。本文档依据 2026-08-05 检索到的 OpenAI 官方文档整理；生产代码里的具体模型名、价格、速率限制和可用工具，仍应以控制台和官方文档为准。

## 1. 官方入口

- API 文档首页：https://developers.openai.com/api/docs
- 快速开始：https://developers.openai.com/api/docs/quickstart
- 模型列表：https://developers.openai.com/api/docs/models
- Responses API 迁移说明：https://developers.openai.com/api/docs/guides/migrate-to-responses
- API Reference：https://platform.openai.com/docs/api-reference

## 2. 当前推荐的调用方向

OpenAI 官方文档当前把 Responses API 作为直接模型请求、工具调用、多模态和智能体式工作流的统一入口。相比旧的 Chat Completions 或 Assistants API，Responses API 支持：

- 文本输入、图片输入和文本输出。
- 内置工具，例如 web search、file search、image generation、code interpreter、remote MCP 等。
- 通过 `previous_response_id` 或 conversation 相关能力延续上下文。
- 流式输出。
- 结构化 JSON 输出。

迁移结论：

- 新项目优先使用 `POST /v1/responses`。
- 旧 Chat Completions 项目可以逐步迁移到 Responses API。
- Assistants API 官方已标记废弃，并提示将在 2026-08-26 关闭；新功能应避免继续依赖 Assistants API。

## 3. 鉴权与环境变量

官方 SDK 默认会从环境变量读取 API Key。

Windows PowerShell：

```powershell
setx OPENAI_API_KEY "你的_api_key"
```

macOS / Linux：

```bash
export OPENAI_API_KEY="你的_api_key"
```

HTTP 请求头：

```http
Authorization: Bearer $OPENAI_API_KEY
Content-Type: application/json
```

基础地址：

```text
https://api.openai.com/v1
```

## 4. SDK 安装

Python：

```bash
pip install openai
```

Node.js：

```bash
npm install openai
```

## 5. 模型选择建议

官方模型页当前建议：

- 复杂推理、代码、质量优先：选择旗舰级 GPT-5.6 Sol。
- 智能与成本平衡：选择 GPT-5.6 Terra。
- 成本敏感、高吞吐：选择 GPT-5.6 Luna。

调用示例中可以先使用官方 quickstart 给出的 `gpt-5.6`。实际生产环境建议：

- 在控制台确认账号可用模型。
- 不把模型名硬编码到业务深处，集中放到配置项。
- 保留可回退模型，避免单一模型临时不可用导致服务中断。

## 6. 最小文本调用

Python：

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5.6",
    input="用一句话介绍这个项目。",
)

print(response.output_text)
```

Node.js：

```javascript
import OpenAI from "openai";

const client = new OpenAI();

const response = await client.responses.create({
  model: "gpt-5.6",
  input: "用一句话介绍这个项目。",
});

console.log(response.output_text);
```

curl：

```bash
curl https://api.openai.com/v1/responses \
  -H "Authorization: Bearer $OPENAI_API_KEY" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "gpt-5.6",
    "input": "用一句话介绍这个项目。"
  }'
```

## 7. 带系统指令的调用

适合给模型固定角色、输出风格和限制条件。

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5.6",
    instructions="你是一个严谨的中文技术文档助手，回答要简洁、可执行。",
    input="给我一份 API 调用注意事项。",
)

print(response.output_text)
```

## 8. 图片与文件输入

Responses API 支持把文件作为 `input_file` 传入。官方文档说明：

- PDF：视觉能力模型会提取文本和页面图片。
- `.docx`、`.pptx`、`.txt`、代码文件：通常提取文本。
- `.xlsx`、`.csv`、`.tsv`：会走表格增强流程。
- 单个请求可以包含多个文件，但文件大小和总大小需要遵守官方限制；规模化前必须复核最新限制和价格。

示例方向：

```python
from openai import OpenAI

client = OpenAI()

uploaded = client.files.create(
    file=open("example.pdf", "rb"),
    purpose="assistants",
)

response = client.responses.create(
    model="gpt-5.6",
    input=[
        {
            "role": "user",
            "content": [
                {"type": "input_text", "text": "总结这个 PDF 的重点。"},
                {"type": "input_file", "file_id": uploaded.id},
            ],
        }
    ],
)

print(response.output_text)
```

说明：如果是大规模知识库检索，不建议每次直接塞大文件，应使用 File Search / Vector Stores 一类检索能力。

## 9. 工具调用

Responses API 可以挂载内置工具或自定义函数。当前官方工具文档覆盖：

- Web search：联网检索。
- File search：从上传文件或向量库检索。
- Image generation：生成或编辑图片。
- Function calling：调用你自己系统里的函数。
- Remote MCP：连接远程 MCP 服务。
- Tool search：按需加载工具定义，官方说明仅 `gpt-5.4` 及更新模型支持。

Web search 示例：

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5.6",
    tools=[{"type": "web_search"}],
    input="查找今天 OpenAI API 文档里 Responses API 的最新说明，并总结。",
)

print(response.output_text)
```

## 10. 结构化 JSON 输出

当业务需要稳定 JSON 时，优先使用 Structured Outputs，而不是让模型自由输出 JSON 文本。

Python 示例：

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5.6",
    input="提取信息：Alice 和 Bob 周五要去科学展。",
    text={
        "format": {
            "type": "json_schema",
            "name": "calendar_event",
            "strict": True,
            "schema": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "participants": {
                        "type": "array",
                        "items": {"type": "string"},
                    },
                    "date": {"type": "string"},
                },
                "required": ["title", "participants", "date"],
                "additionalProperties": False,
            },
        }
    },
)

print(response.output_text)
```

使用建议：

- 给前端、数据库、工作流系统返回数据时使用结构化输出。
- 需要模型调用系统函数时使用 function calling。
- `json_object` 只能保证 JSON 形态，不等于严格符合 schema。

## 11. 流式输出

长文本、聊天界面、实时日志类场景建议开启 stream。官方文档当前说明 HTTP 流式输出基于 SSE。

Python 示例：

```python
from openai import OpenAI

client = OpenAI()

stream = client.responses.create(
    model="gpt-5.6",
    input="写一段 300 字的项目介绍。",
    stream=True,
)

for event in stream:
    if event.type == "response.output_text.delta":
        print(event.delta, end="")
```

## 12. 图片生成

官方图片文档当前说明可以用 Image API 或 Responses API 生成/编辑图片；当前图片生成模型包含 `gpt-image-2` 等。

Responses API 示例方向：

```python
from openai import OpenAI

client = OpenAI()

response = client.responses.create(
    model="gpt-5.6",
    input="生成一张干净的产品海报背景图，科技感，留出标题区域。",
    tools=[{"type": "image_generation"}],
)

for item in response.output:
    if item.type == "image_generation_call":
        print(item.result)
```

生产建议：

- 图片生成成本和耗时通常高于文本，应单独限流。
- 保存生成结果时记录 prompt、模型、尺寸、创建时间和用户 ID。
- 对外提供图片能力时需要设置内容安全和文件大小限制。

## 13. 常见错误处理

建议业务层统一处理以下场景：

- 401：API Key 缺失或无效。
- 403：账号、项目或模型权限不足。
- 429：速率限制或额度限制。
- 400：请求参数错误，例如模型名、schema、工具参数不合法。
- 500/502/503：服务端或网络临时异常，适合指数退避重试。

重试建议：

- 对 429 和 5xx 做有限次数重试。
- 对 400/401/403 不要盲目重试，应直接暴露明确错误。
- 所有请求记录 `model`、耗时、状态码、错误类型，但不要记录完整 API Key。

## 14. 对本项目的接口设计参考

如果后续要给 MiniMax H3 本地服务做 OpenAI-compatible 调用层，建议：

- 对外路径使用 `/v1/*`，内部现有 Web API 保持 `/api/*` 不动。
- 新增适配层，不要替换当前 Web 页面调用。
- 认证沿用 `Authorization: Bearer <LOCAL_API_KEY>`。
- 返回结构尽量接近 OpenAI：`id`、`object`、`created_at`、`status`、`model`、`error`。
- 异步生成类任务要提供创建、查询状态、下载结果三个端点。
- 本地扩展字段必须清楚标注，例如尾帧、多参考图等不是 OpenAI 标准字段。

## 15. 最小交付清单

给其他用户调用前，至少准备：

- API Key 或本地 Token 获取方式。
- Base URL。
- 可用模型名。
- 最小 curl 示例。
- Python / Node.js 示例。
- 请求参数表。
- 返回字段表。
- 错误码表。
- 速率限制和文件大小限制。
- 是否兼容官方 SDK 的说明。

## 16. 官方来源

- Developer quickstart：https://developers.openai.com/api/docs/quickstart
- Models：https://developers.openai.com/api/docs/models
- Text generation：https://developers.openai.com/api/docs/guides/text
- Using tools：https://developers.openai.com/api/docs/guides/tools
- File inputs：https://developers.openai.com/api/docs/guides/file-inputs
- Images and vision：https://developers.openai.com/api/docs/guides/images-vision
- Structured Outputs：https://developers.openai.com/api/docs/guides/structured-outputs
- Streaming responses：https://developers.openai.com/api/docs/guides/streaming-responses
- Migrate to Responses：https://developers.openai.com/api/docs/guides/migrate-to-responses
- Assistants migration guide：https://developers.openai.com/api/docs/assistants/migration
