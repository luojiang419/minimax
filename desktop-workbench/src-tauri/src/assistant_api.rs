use serde::Deserialize;
use serde_json::{json, Value};
use std::time::Duration;

pub fn normalize_base(raw: &str) -> Result<String, String> {
    let value = raw.trim();
    if value.is_empty() {
        return Err("请填写服务地址".into());
    }
    let value = if value.to_ascii_lowercase().starts_with("http://")
        || value.to_ascii_lowercase().starts_with("https://")
    {
        value.to_string()
    } else {
        let local = value.starts_with("localhost")
            || value.starts_with("127.")
            || value.starts_with("[::1]");
        format!("{}://{value}", if local { "http" } else { "https" })
    };
    let mut url = url::Url::parse(&value).map_err(|_| "服务地址格式无效")?;
    if !matches!(url.scheme(), "http" | "https")
        || !url.username().is_empty()
        || url.password().is_some()
        || url.query().is_some()
        || url.fragment().is_some()
    {
        return Err("请输入不含密钥、查询参数的 HTTP 服务地址".into());
    }
    let mut path = url.path().trim_end_matches('/').to_string();
    for suffix in ["/responses", "/chat/completions", "/models"] {
        if path.to_ascii_lowercase().ends_with(suffix) {
            path.truncate(path.len() - suffix.len());
            break;
        }
    }
    if path.is_empty() {
        path = "/v1".into();
    }
    url.set_path(&path);
    Ok(url.to_string().trim_end_matches('/').into())
}

#[derive(Deserialize)]
pub struct Message {
    role: String,
    content: String,
}

#[derive(Deserialize)]
#[serde(rename_all = "camelCase")]
pub struct ChatRequest {
    base_url: String,
    api_key: String,
    api_type: String,
    model: String,
    messages: Vec<Message>,
}

fn chat(request: ChatRequest) -> Result<String, String> {
    if request.model.trim().is_empty()
        || request.messages.is_empty()
        || request.messages.len() > 40
        || request
            .messages
            .iter()
            .any(|m| !matches!(m.role.as_str(), "user" | "assistant") || m.content.len() > 32000)
    {
        return Err("请填写模型及有效的对话消息（最多 20 轮）".into());
    }
    let responses = request.api_type == "OpenAI Responses API";
    let endpoint = format!(
        "{}/{}",
        normalize_base(&request.base_url)?,
        if responses {
            "responses"
        } else {
            "chat/completions"
        }
    );
    let messages: Vec<Value> = request
        .messages
        .iter()
        .map(|m| json!({"role":m.role,"content":m.content}))
        .collect();
    let body = if responses {
        json!({"model":request.model,"input":messages,"stream":false})
    } else {
        json!({"model":request.model,"messages":messages,"stream":false})
    };
    let agent = ureq::AgentBuilder::new()
        .timeout_connect(Duration::from_secs(10))
        .timeout(Duration::from_secs(90))
        .build();
    let mut call = agent.post(&endpoint).set("Accept", "application/json");
    if !request.api_key.trim().is_empty() {
        call = call.set(
            "Authorization",
            &format!("Bearer {}", request.api_key.trim()),
        );
    }
    let response = call.send_json(body).map_err(|e| match e {
        ureq::Error::Status(code, response) => {
            let detail = response
                .into_json::<Value>()
                .ok()
                .and_then(|v| {
                    v.pointer("/error/message")
                        .and_then(Value::as_str)
                        .map(str::to_string)
                })
                .unwrap_or_default();
            format!("对话请求失败（HTTP {code}）：{detail}")
        }
        ureq::Error::Transport(_) => "对话连接失败或超时，请检查服务地址与网络".into(),
    })?;
    let value: Value = response.into_json().map_err(|_| "接口返回了无效 JSON")?;
    let text = if responses {
        value["output"]
            .as_array()
            .into_iter()
            .flatten()
            .flat_map(|o| o["content"].as_array().into_iter().flatten())
            .filter(|c| c["type"] == "output_text")
            .filter_map(|c| c["text"].as_str())
            .collect::<Vec<_>>()
            .join("\n")
    } else {
        let content = &value["choices"][0]["message"]["content"];
        content.as_str().map(str::to_string).unwrap_or_else(|| {
            content
                .as_array()
                .into_iter()
                .flatten()
                .filter_map(|c| c["text"].as_str())
                .collect::<Vec<_>>()
                .join("\n")
        })
    };
    if text.trim().is_empty() {
        return Err("接口没有返回对话内容，请检查模型及接口协议".into());
    }
    Ok(text)
}

#[tauri::command]
pub async fn chat_assistant_api(request: ChatRequest) -> Result<String, String> {
    tauri::async_runtime::spawn_blocking(move || chat(request))
        .await
        .map_err(|_| "对话任务异常结束")?
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::{Read, Write};
    #[test]
    #[ignore = "使用本机已保存的助手配置发送一次真实对话"]
    fn live_configured_chat() {
        let root = super::super::project_root().unwrap();
        let providers: Value = serde_json::from_slice(
            &std::fs::read(root.join("config/assistant-providers.json")).unwrap(),
        )
        .unwrap();
        let provider = providers
            .as_array()
            .unwrap()
            .iter()
            .find(|p| p["enabled"] != false)
            .unwrap();
        let key = super::super::assistant::unprotect_assistant_key(
            provider["encryptedKey"].as_str().unwrap().into(),
        )
        .unwrap();
        let result = chat(ChatRequest {
            base_url: provider["baseUrl"].as_str().unwrap().into(),
            api_key: key,
            api_type: provider["apiType"]
                .as_str()
                .unwrap_or("OpenAI Chat Completions API")
                .into(),
            model: provider["defaultModel"].as_str().unwrap().into(),
            messages: vec![Message {
                role: "user".into(),
                content: "请只回复：API测试成功".into(),
            }],
        })
        .unwrap();
        let evidence = root.join("outputs/workbench-ux-validation");
        std::fs::create_dir_all(&evidence).unwrap();
        std::fs::write(
            evidence.join("live-chat.json"),
            serde_json::to_vec_pretty(
                &json!({"ok":true,"model":provider["defaultModel"],"response":result}),
            )
            .unwrap(),
        )
        .unwrap();
        println!("真实对话成功，返回 {} 字符", result.chars().count());
    }
    #[test]
    fn supplier_paths_survive_normalization() {
        for (raw, expected) in [
            ("api.deepseek.com", "https://api.deepseek.com/v1"),
            ("http://127.0.0.1:8000", "http://127.0.0.1:8000/v1"),
            (
                "https://open.bigmodel.cn/api/paas/v4/chat/completions",
                "https://open.bigmodel.cn/api/paas/v4",
            ),
            (
                "https://generativelanguage.googleapis.com/v1beta/openai/models/",
                "https://generativelanguage.googleapis.com/v1beta/openai",
            ),
        ] {
            assert_eq!(normalize_base(raw).unwrap(), expected);
        }
        assert!(normalize_base("https://example.com?key=secret").is_err());
    }
    #[test]
    fn chat_uses_selected_protocol_and_rejects_empty_success() {
        for (kind, path, body, success) in [
            (
                "Chat",
                "chat/completions",
                r#"{"choices":[{"message":{"content":"hello"}}]}"#,
                true,
            ),
            (
                "OpenAI Responses API",
                "responses",
                r#"{"output":[{"content":[{"type":"output_text","text":"hello"}]}]}"#,
                true,
            ),
            (
                "Chat",
                "chat/completions",
                r#"{"data":[{"id":"model"}]}"#,
                false,
            ),
        ] {
            let listener = std::net::TcpListener::bind("127.0.0.1:0").unwrap();
            let address = listener.local_addr().unwrap();
            let server = std::thread::spawn(move || {
                let (mut stream, _) = listener.accept().unwrap();
                let mut data = Vec::new();
                loop {
                    let mut buf = [0; 4096];
                    let n = stream.read(&mut buf).unwrap();
                    if n == 0 {
                        break;
                    }
                    data.extend_from_slice(&buf[..n]);
                    if let Some(end) = data.windows(4).position(|w| w == b"\r\n\r\n") {
                        let head = String::from_utf8_lossy(&data[..end]).to_lowercase();
                        let size = head
                            .lines()
                            .find_map(|l| {
                                l.strip_prefix("content-length: ")
                                    .and_then(|v| v.parse::<usize>().ok())
                            })
                            .unwrap();
                        if data.len() >= end + 4 + size {
                            break;
                        }
                    }
                }
                let request = String::from_utf8_lossy(&data);
                assert!(request.starts_with(&format!("POST /v1/{path} HTTP")));
                assert!(request
                    .to_lowercase()
                    .contains("authorization: bearer fixture"));
                assert!(request.contains("test-model") && request.contains("test message"));
                write!(stream,"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\nContent-Length: {}\r\nConnection: close\r\n\r\n{body}",body.len()).unwrap();
            });
            let result = chat(ChatRequest {
                base_url: format!("http://{address}"),
                api_key: "fixture".into(),
                api_type: kind.into(),
                model: "test-model".into(),
                messages: vec![Message {
                    role: "user".into(),
                    content: "test message".into(),
                }],
            });
            server.join().unwrap();
            assert_eq!(result.is_ok(), success);
            if success {
                assert_eq!(result.unwrap(), "hello");
            }
        }
    }
}
